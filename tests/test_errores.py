"""
Errores a GlitchTip sin datos personales (radar/errores.py).

Las pruebas de punta a punta inicializan el SDK real con un transporte que guarda los eventos en memoria:
así se revisa exactamente lo que saldría hacia GlitchTip, sin red.
"""

import json
import logging

import httpx
import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from radar import errores

RUT = "12.345.678-9"
DIRECCION = "Avenida Pajaritos 1234"
LAT, LON = -33.5106721, -70.7579123
CORREO = "vecina@example.com"
NOMBRE = "JUAN PEREZ"


class TransporteEnMemoria(Transport):
    def __init__(self, options=None):
        super().__init__(options)
        self.sobres = []

    def capture_envelope(self, envelope):
        self.sobres.append(envelope)

    def eventos(self):
        return [json.loads(item.payload.get_bytes()) for sobre in self.sobres for item in sobre.items
                if item.type == "event"]


@pytest.fixture
def glitchtip():
    transporte = TransporteEnMemoria()
    sentry_sdk.get_isolation_scope().clear_breadcrumbs()  # migas de otras pruebas
    sentry_sdk.init(**errores.opciones("https://clave@errores.example.invalid/4", "pruebas", "0.0.0"),
                    transport=transporte)
    yield transporte
    sentry_sdk.get_client().close()
    # Vuelve a un cliente inactivo. dsn="" explícito: sin él, init() leería SENTRY_DSN del entorno y dejaría
    # un cliente real y sin filtros para el resto de la suite.
    sentry_sdk.init(dsn="")


def _texto(eventos):
    return json.dumps(eventos, ensure_ascii=False)


def _sin_datos_personales(texto):
    for dato in (RUT, "12345678", DIRECCION, "Pajaritos", "33.5106", "70.7579", CORREO, NOMBRE):
        assert dato not in texto, f"{dato!r} llegó a GlitchTip"


# --- Opciones del SDK --------------------------------------------------------------------------------------

def test_opciones_sin_pii_ni_variables_locales_ni_cuerpo():
    o = errores.opciones("https://k@h/1", "maiproject-qa", "1.2.3")
    assert o["send_default_pii"] is False
    assert o["include_local_variables"] is False
    assert o["max_request_body_size"] == "never"
    assert o["traces_sample_rate"] == 0.0
    assert o["environment"] == "maiproject-qa" and o["release"] == "radar@1.2.3"


def test_sin_dsn_no_se_activa(monkeypatch):
    def no_debe_llamarse(**opciones):
        raise AssertionError("sin SENTRY_DSN no se inicializa el SDK")

    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(sentry_sdk, "init", no_debe_llamarse)
    assert errores.configurar("1.0.0") is False


def test_ambiente_por_variable_de_entorno(monkeypatch):
    capturadas = {}
    monkeypatch.setenv("SENTRY_DSN", "https://k@h.invalid/1")
    monkeypatch.setenv("SENTRY_ENVIRONMENT", "maiproject-qa")
    monkeypatch.setattr(sentry_sdk, "init", lambda **o: capturadas.update(o))
    assert errores.configurar("1.0.0") is True
    assert capturadas["environment"] == "maiproject-qa"
    monkeypatch.setenv("SENTRY_ENVIRONMENT", " ")
    errores.configurar("1.0.0")
    assert capturadas["environment"] == "produccion"


# --- Tachado de textos -------------------------------------------------------------------------------------

@pytest.mark.parametrize("texto", [f"rut {RUT}", "rut 12345678-K", f"escribir a {CORREO}", f"punto {LAT},{LON}"])
def test_tachar_rut_correo_y_coordenadas(texto):
    assert errores.TACHADO in errores.tachar(texto)


@pytest.mark.parametrize("texto", ["línea 42 de views.py", "versión 1.1.1", "radio 150 m", "Python 3.12"])
def test_tachar_no_toca_textos_tecnicos(texto):
    assert errores.tachar(texto) == texto


def test_marcas_de_tiempo_no_se_tachan():
    evento = errores.antes_de_enviar({"timestamp": "2026-12-16T21:14:59.355123Z", "message": "x"})
    assert evento["timestamp"] == "2026-12-16T21:14:59.355123Z"


# --- before_send con un evento de petición realista ---------------------------------------------------------

def test_peticion_queda_solo_con_metodo_ruta_y_cabeceras_permitidas():
    evento = errores.antes_de_enviar({
        "request": {
            "method": "GET",
            "url": f"https://radar.maiproject.cl/panel/informe?lat={LAT}&lon={LON}",
            "query_string": f"lat={LAT}&lon={LON}&q={DIRECCION}",
            "data": {"q": DIRECCION},
            "cookies": {"csrftoken": "x"},
            "env": {"REMOTE_ADDR": "190.1.2.3"},
            "headers": {"User-Agent": "Safari", "Referer": f"https://radar.maiproject.cl/?q={DIRECCION}",
                        "X-Forwarded-For": "190.1.2.3", "Cookie": "csrftoken=x"},
        },
        "user": {"ip_address": "190.1.2.3"},
    })
    assert evento["request"] == {"method": "GET", "url": "https://radar.maiproject.cl/panel/informe",
                                 "headers": {"User-Agent": "Safari"}}
    assert "user" not in evento
    _sin_datos_personales(_texto(evento))


def test_claves_sensibles_en_cualquier_nivel():
    miga = {"category": "x", "data": {"registro": {"rut_negoci": "1", "razon_soci": NOMBRE,
                                                   "giro": "botillería", "estado_pat": "VIGENTE"}}}
    registro = errores.antes_de_enviar({"breadcrumbs": {"values": [miga]}})["breadcrumbs"]["values"][0]["data"][
        "registro"]
    assert registro["rut_negoci"] == registro["razon_soci"] == registro["giro"] == errores.TACHADO
    assert registro["estado_pat"] == "VIGENTE"


def test_extra_solo_lista_blanca():
    evento = errores.antes_de_enviar({"extra": {"status_code": 400,
                                                "request": f"<WSGIRequest: GET '/?q={DIRECCION}'>"}})
    assert evento["extra"] == {"status_code": 400}


def test_claves_tecnicas_solo_se_respetan_en_el_nivel_superior():
    evento = errores.antes_de_enviar({"level": "error", "breadcrumbs": {"values": [
        {"type": "default", "category": "x", "data": {"type": f"punto {LAT}", "level": RUT}}]}})
    datos = evento["breadcrumbs"]["values"][0]["data"]
    assert evento["level"] == "error"
    assert RUT not in json.dumps(datos) and "33.5106" not in json.dumps(datos)


def test_transaccion_con_url_cruda_se_reemplaza():
    evento = errores.antes_de_enviar({"transaction": f"/buscar/{DIRECCION}", "transaction_info": {"source": "url"}})
    assert evento["transaction"] == errores.TRANSACCION_SIN_RUTA
    ruta = errores.antes_de_enviar({"transaction": "/panel/informe/", "transaction_info": {"source": "route"}})
    assert ruta["transaction"] == "/panel/informe/"


def test_migas_registradas_antes_de_activar_se_limpian_al_enviar():
    evento = errores.antes_de_enviar({"breadcrumbs": {"values": [{"category": "httplib", "type": "http", "data": {
        "url": "https://gis.maipu.cl/x/query?geometry=-70.76,-33.48", "http.query": "geometry=-70.76%2C-33.48"}}]}})
    assert evento["breadcrumbs"]["values"][0]["data"] == {"url": "https://gis.maipu.cl/x/query"}


def test_miga_de_log_queda_como_plantilla():
    registro = logging.LogRecord("nucleo.geocode", logging.WARNING, __file__, 1, "buscando %s", (DIRECCION,), None)
    miga = errores.antes_de_miga({"type": "log", "message": f"buscando {DIRECCION}", "data": {"x": DIRECCION}},
                                 {"log_record": registro})
    assert miga["message"] == "buscando %s" and "data" not in miga


def test_miga_http_sin_query_y_sql_sin_datos():
    http = errores.antes_de_miga({"category": "httplib", "data": {
        "url": f"https://gis.maipu.cl/geocode?SingleLine={DIRECCION}", "http.query": f"SingleLine={DIRECCION}",
        "method": "GET", "status_code": 200}})
    assert http["data"] == {"url": "https://gis.maipu.cl/geocode", "method": "GET", "status_code": 200}
    sql = errores.antes_de_miga({"category": "query", "message": "SELECT 1 WHERE x = %s",
                                 "data": {"db.params": [RUT]}})
    assert sql["data"] == {}


# --- De punta a punta con el SDK real -----------------------------------------------------------------------

def test_excepcion_con_datos_en_variables_y_mensaje(glitchtip):
    def cargar_patente():
        registro = {"rut_negoci": RUT, "razon_soci": NOMBRE, "direc_rep_": DIRECCION}  # noqa: F841
        raise ValueError(f"no se pudo geocodificar {DIRECCION} ({LAT}, {LON}) del RUT {RUT}")

    try:
        cargar_patente()
    except ValueError:
        sentry_sdk.capture_exception()
    sentry_sdk.flush()

    eventos = glitchtip.eventos()
    assert len(eventos) == 1
    cuadros = eventos[0]["exception"]["values"][0]["stacktrace"]["frames"]
    assert cuadros and all("vars" not in c for c in cuadros)
    assert cuadros[-1]["function"] == "cargar_patente"  # la traza sigue sirviendo para diagnosticar
    assert eventos[0]["exception"]["values"][0]["type"] == "ValueError"
    assert eventos[0]["exception"]["values"][0]["value"] == errores.MENSAJE_OCULTO
    assert eventos[0]["environment"] == "pruebas"
    _sin_datos_personales(_texto(eventos))


def test_log_de_error_y_migas_de_httpx(glitchtip):
    def respuesta(request):
        return httpx.Response(200, json={"candidates": []})

    with httpx.Client(transport=httpx.MockTransport(respuesta)) as cliente:
        cliente.get("https://gis.maipu.cl/geocode", params={"SingleLine": DIRECCION, "location": f"{LON},{LAT}"})
    logging.getLogger("nucleo.geocode").warning("buscando %s en %s", DIRECCION, LAT)
    logging.getLogger("nucleo.geocode").error("geocodificador sin respuesta para %s (%s, %s)", DIRECCION, LAT, LON)
    sentry_sdk.flush()

    eventos = glitchtip.eventos()
    assert len(eventos) == 1
    migas = eventos[0]["breadcrumbs"]["values"]
    http = [m for m in migas if m.get("category") == "httplib"]
    assert http and http[0]["data"]["url"] == "https://gis.maipu.cl/geocode"
    assert eventos[0]["logentry"] == {"message": "geocodificador sin respuesta para %s (%s, %s)"}
    logs = [m for m in migas if m.get("type") == "log"]
    assert logs and logs[-1]["message"] == "buscando %s en %s" and "data" not in logs[-1]
    _sin_datos_personales(_texto(eventos))


@pytest.mark.django_db
def test_peticion_que_falla_por_wsgi(glitchtip, monkeypatch, settings):
    """
    Una vista que revienta con la búsqueda del vecino en la query string, el Referer y la IP. Pasa por la
    aplicación WSGI real (la que usa gunicorn): ahí el SDK agrega la URL, la query y las cabeceras.
    """
    from urllib.parse import urlencode
    from wsgiref.util import setup_testing_defaults

    from django.core.wsgi import get_wsgi_application

    import web.views

    settings.ALLOWED_HOSTS = ["radar.maiproject.cl"]

    def falla(*args, **kwargs):
        raise RuntimeError(f"falla de prueba con {DIRECCION}")

    monkeypatch.setattr(web.views, "render", falla)
    entorno = {"HTTP_HOST": "radar.maiproject.cl", "PATH_INFO": "/", "REQUEST_METHOD": "GET",
               "QUERY_STRING": urlencode({"q": DIRECCION, "lat": LAT, "lon": LON}),
               "HTTP_REFERER": f"https://radar.maiproject.cl/?q={RUT}", "HTTP_USER_AGENT": "Safari",
               "HTTP_X_FORWARDED_FOR": "190.1.2.3", "REMOTE_ADDR": "190.1.2.3"}
    setup_testing_defaults(entorno)
    respuesta = get_wsgi_application()(entorno, lambda estado, cabeceras, exc_info=None: None)
    b"".join(respuesta)
    sentry_sdk.flush()

    eventos = glitchtip.eventos()
    assert len(eventos) == 1
    assert eventos[0]["exception"]["values"][0]["type"] == "RuntimeError"
    assert eventos[0]["request"] == {"method": "GET", "url": "http://radar.maiproject.cl/",
                                     "headers": {"Host": "radar.maiproject.cl", "User-Agent": "Safari"}}
    assert "190.1.2.3" not in _texto(eventos)
    _sin_datos_personales(_texto(eventos))


@pytest.mark.django_db
def test_host_no_permitido_con_busqueda_en_la_query(glitchtip, settings):
    """
    DisallowedHost: Django lo registra en django.security con extra={"request": request}, cuyo repr incluye la
    query (hallazgo del árbitro). Nada de la búsqueda puede llegar a GlitchTip.
    """
    from urllib.parse import urlencode
    from wsgiref.util import setup_testing_defaults

    from django.core.wsgi import get_wsgi_application

    settings.ALLOWED_HOSTS = ["radar.maiproject.cl"]
    entorno = {"HTTP_HOST": "otro.example", "PATH_INFO": "/panel/Avenida-Pajaritos-1234/", "REQUEST_METHOD": "GET",
               "QUERY_STRING": urlencode({"q": DIRECCION, "lat": LAT, "lon": LON})}
    setup_testing_defaults(entorno)
    b"".join(get_wsgi_application()(entorno, lambda estado, cabeceras, exc_info=None: None))
    sentry_sdk.flush()

    eventos = glitchtip.eventos()
    assert eventos, "el error de host no permitido debería reportarse"
    assert all(set(e.get("extra", {})) <= errores.EXTRA_PERMITIDOS for e in eventos)
    assert all(e.get("request", {}).get("url") in (None, "http://otro.example/") for e in eventos)
    _sin_datos_personales(_texto(eventos))
