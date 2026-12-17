"""
Envío de errores a GlitchTip (errores.maiproject.cl), sin datos personales.

GlitchTip es open source (MIT) y compatible con el SDK de Sentry (sentry-sdk, MIT): los errores van a nuestro
servidor, nunca a sentry.io. Sin SENTRY_DSN no se envía nada (desarrollo y pruebas).

Qué datos personales pasan por Radar y por qué no llegan a GlitchTip:
- Lo que escribe o marca el vecino: la dirección buscada, sus coordenadas («Usar mi ubicación») y el giro.
  Viajan en la query string y en el cuerpo de las peticiones, y en las URL que Radar arma para el
  geocodificador y el GIS.
- La carga del GIS pide solo campos de una lista blanca (nucleo/loader.py, nucleo/privacy.py), así que RUT,
  razón social y datos del representante no deberían llegar a la app. Aun así se filtran aquí por si un
  cambio futuro los trae: el filtro no depende de que la carga esté bien.

Defensa en capas (todas configuradas aquí y probadas en tests/test_errores.py):
1. Opciones del SDK: sin PII por defecto, sin variables locales en las trazas, sin cuerpo de la petición.
2. before_send: de la petición quedan solo el método, la ruta sin query y cabeceras de una lista permitida.
3. before_breadcrumb: a las URL de las llamadas salientes (httpx) se les quita la query; los datos de las
   consultas SQL no se envían.
4. Textos libres: una dirección escrita por el vecino no se puede reconocer con un patrón. Por eso:
   - de un log se envía la PLANTILLA («sin respuesta para %s»), nunca el texto armado ni sus valores;
   - de una excepción se envían el tipo, el módulo y la traza (archivo, línea, función), no su mensaje.
   Además, en todos los textos que quedan (migas, capture_message, extras) se tachan RUT, correos y
   coordenadas.
"""

import os
import re

# Cabeceras de la petición que sí se envían: sirven para diagnosticar y no identifican al vecino. El resto
# (Referer con la query, Cookie, X-Forwarded-For, Authorization...) se descarta.
CABECERAS_PERMITIDAS = frozenset({"host", "user-agent", "accept", "accept-language", "content-type",
                                  "content-length", "hx-request"})

TACHADO = "[Filtrado]"

# RUT chileno con o sin puntos (12.345.678-9, 12345678-K); exige guion y dígito verificador para no tachar
# cualquier número.
_RUT = re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b")
_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Coordenadas: números con 4 o más decimales (≈ 11 m). Los números del código (líneas, conteos, versiones)
# no tienen tantos decimales.
_COORDENADA = re.compile(r"-?\b\d{1,3}\.\d{4,}\b")
_PATRONES = (_RUT, _CORREO, _COORDENADA)

# Claves que nunca se envían, en cualquier nivel del evento (por si una integración futura las agrega).
CLAVES_SENSIBLES = frozenset({
    "q", "lat", "lon", "giro", "direccion", "texto", "consulta", "frente_via",
    "rut_negoci", "razon_soci", "nombre_rep", "rut_rep_le", "direc_rep_", "direc_nego",
    "cookies", "query_string",
})

# Campos técnicos del NIVEL SUPERIOR del evento que no se revisan: su formato lo exige GlitchTip (una marca de
# tiempo con decimales parecería una coordenada) y no traen datos del vecino. Más abajo en el evento (extra,
# migas) se revisa todo, aunque la clave se llame igual.
CLAVES_TECNICAS = frozenset({"timestamp", "start_timestamp", "event_id", "release", "environment", "platform",
                             "sdk", "modules", "contexts", "debug_meta", "level", "type"})


def tachar(texto: str) -> str:
    """Tacha RUT, correos y coordenadas dentro de un texto; deja el resto, que sirve para diagnosticar."""
    for patron in _PATRONES:
        texto = patron.sub(TACHADO, texto)
    return texto


# Lo único que se conserva de "extra": Django y el SDK ponen ahí, por ejemplo, el repr de la petición
# («<WSGIRequest: GET '/?q=...'>»), que trae la query del vecino.
EXTRA_PERMITIDOS = frozenset({"status_code"})

# Nombre fijo de la transacción cuando el SDK no pudo resolver la ruta y usaría la URL cruda.
TRANSACCION_SIN_RUTA = "[ruta no resuelta]"


def _limpiar_clave(clave, item):
    clave = str(clave).lower()
    if clave in CLAVES_SENSIBLES and item not in (None, "", {}, []):
        return TACHADO
    return _limpiar(item)


def _limpiar(valor):
    """Recorre el evento: tacha textos (y números con forma de coordenada) y borra las claves sensibles."""
    if isinstance(valor, str):
        return tachar(valor)
    if isinstance(valor, float) and _COORDENADA.fullmatch(repr(valor)):
        return TACHADO
    if isinstance(valor, dict):
        return {clave: _limpiar_clave(clave, item) for clave, item in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_limpiar(item) for item in valor]
    return valor


def _sin_query(url):
    return url.split("?", 1)[0].split("#", 1)[0] if isinstance(url, str) else url


def _limpiar_peticion(peticion: dict) -> dict:
    cabeceras = {k: v for k, v in (peticion.get("headers") or {}).items() if k.lower() in CABECERAS_PERMITIDAS}
    limpia = {clave: valor for clave, valor in (("method", peticion.get("method")),
                                                 ("url", _sin_query(peticion.get("url")))) if valor}
    if cabeceras:
        limpia["headers"] = cabeceras
    return limpia


MENSAJE_OCULTO = "[mensaje oculto: puede traer datos del vecino; ver tipo, archivo y línea]"


def _solo_plantilla_del_log(event):
    """Deja del log solo la plantilla del mensaje (sin el texto armado ni los valores)."""
    entrada = event.get("logentry")
    if not isinstance(entrada, dict):
        return
    plantilla = entrada.get("message")
    event["logentry"] = {"message": plantilla} if plantilla else {"message": MENSAJE_OCULTO}


def antes_de_enviar(event, hint=None):
    """before_send: limpia la petición y todos los textos del evento."""
    if isinstance(event.get("request"), dict):
        event["request"] = _limpiar_peticion(event["request"])
    event.pop("user", None)
    if isinstance(event.get("extra"), dict):
        event["extra"] = {k: v for k, v in event["extra"].items() if k in EXTRA_PERMITIDOS}
    if (event.get("transaction_info") or {}).get("source") == "url":
        # Ruta no resuelta: la ruta cruda podría traer datos; se quitan de la transacción y de la URL.
        if event.get("transaction"):
            event["transaction"] = TRANSACCION_SIN_RUTA
        url = (event.get("request") or {}).get("url")
        if isinstance(url, str) and "://" in url:
            esquema, resto = url.split("://", 1)
            event["request"]["url"] = f"{esquema}://{resto.split('/', 1)[0]}/"
    _solo_plantilla_del_log(event)
    # Las migas ya pasaron por antes_de_miga al registrarse; se repite por si alguna se registró antes de
    # activar el SDK (es idempotente).
    migas = (event.get("breadcrumbs") or {}).get("values")
    if migas:
        event["breadcrumbs"]["values"] = [antes_de_miga(m) for m in migas]
    for valor in (event.get("exception") or {}).get("values") or []:
        if valor.get("value"):
            valor["value"] = MENSAJE_OCULTO
    # Las trazas no deberían traer variables (include_local_variables=False); si alguna llega, se quita.
    for clave in ("exception", "threads"):
        for valor in (event.get(clave) or {}).get("values") or []:
            for cuadro in (valor.get("stacktrace") or {}).get("frames") or []:
                cuadro.pop("vars", None)
    return {clave: (valor if clave in CLAVES_TECNICAS else _limpiar_clave(clave, valor))
            for clave, valor in event.items()}


def antes_de_miga(miga, hint=None):
    """before_breadcrumb: logs como plantilla, URL salientes sin query y consultas SQL sin sus datos."""
    registro = (hint or {}).get("log_record")
    if registro is not None:
        # La miga de un log trae el texto ya armado: se reemplaza por la plantilla, sin sus valores.
        miga["message"] = str(registro.msg) if registro.msg else MENSAJE_OCULTO
        miga.pop("data", None)
        return _limpiar(miga)
    datos = miga.get("data")
    if isinstance(datos, dict):
        if miga.get("category") == "query":
            miga["data"] = {}
        else:
            if "url" in datos:
                datos["url"] = _sin_query(datos["url"])
            for clave in ("http.query", "http.fragment"):
                datos.pop(clave, None)
    return _limpiar(miga)


def opciones(dsn: str, entorno: str, version: str) -> dict:
    """Opciones de sentry_sdk.init. Separadas de configurar() para poder probarlas sin enviar nada."""
    return {
        "dsn": dsn,
        "environment": entorno,
        "release": f"radar@{version}",
        "send_default_pii": False,
        "include_local_variables": False,
        "max_request_body_size": "never",
        "before_send": antes_de_enviar,
        "before_breadcrumb": antes_de_miga,
        # Sin trazas de rendimiento: solo errores.
        "traces_sample_rate": 0.0,
    }


def configurar(version: str) -> bool:
    """Activa el envío si hay SENTRY_DSN. Devuelve True si quedó activo."""
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    import sentry_sdk

    sentry_sdk.init(**opciones(dsn, os.environ.get("SENTRY_ENVIRONMENT", "produccion").strip() or "produccion",
                               version))
    return True
