"""Comercio cercano: tipos de patente, rubro aproximado, filtros y agregados (código SII y antigüedad)."""
import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.test import Client

from api import comercio, views as api_views
from nucleo import prc_config
from nucleo.clasificacion_patentes import Clasificador, antiguedad
from nucleo.ingest import codigo_sii, fecha_iso, normalize_patente
from nucleo.loader import PATENTE_FIELDS_BY_LAYER
from territorio import carga
from territorio.models import Patente

from .test_informe import LAT, LON, gis_falso, via_a

CFG = prc_config.cargar()["comercio_cercano"]
CLAS = Clasificador(CFG)
SPRITE = (Path(__file__).resolve().parents[1] / "web" / "templates" / "web" / "iconos.svg").read_text(encoding="utf-8")


# ——— Configuración y clasificación (sin base) ———

def test_configuracion_valida_e_iconos_existen():
    assert CLAS.validar() == []
    for f in [*CFG["familias"], CFG["familia_por_defecto"]]:
        assert f'id="{f["icono"]}"' in SPRITE, f["icono"]
    assert 'id="i-r-casa"' in SPRITE


def test_categorias_cubren_los_subtipos_verificados_del_gis():
    """Valores leídos del GIS el 2026-12-01."""
    esperado = {("Comerciales", "COMERCIALES"): "comercial", ("Comerciales", "MEF"): "mef",
                ("Comerciales", "COOPERATIVA"): "cooperativa", ("Comerciales", "EXENTO"): "exento",
                ("Comerciales", "AMBULANTE"): "ambulante", ("Industriales", "INDUSTRIALES"): "industrial",
                ("Alcoholes", None): "alcoholes", ("Comerciales", "otro"): "comercial", ("Comerciales", None): "comercial"}
    for (capa, sub), cat in esperado.items():
        assert CLAS.categoria(capa, sub) == cat, (capa, sub)


def test_ambulantes_parten_ocultos_y_no_suman():
    amb = next(c for c in CFG["categorias"] if c["codigo"] == "ambulante")
    assert amb["visible_inicial"] is False and amb["en_total"] is False
    assert all(c["visible_inicial"] and c["en_total"] for c in CFG["categorias"] if c["codigo"] != "ambulante")


@pytest.mark.parametrize("actividad, cod, capa, familia", [
    ("CUALQUIER COSA", "472200", "Comerciales", "alcohol"),      # el prefijo más largo (4722) gana sobre 472
    ("CUALQUIER COSA", "472100", "Comerciales", "almacen"),
    ("CUALQUIER COSA", "561000", "Comerciales", "comida"),
    ("PELUQUERIA CANINA", None, "Comerciales", "mascotas"),
    ("BARBERIA", None, "Comerciales", "belleza"),
    ("BAR Y RESTAURANT", None, "Comerciales", "alcohol"),
    ("PUBLICIDAD Y DISEÑO", None, "Comerciales", "oficina"),        # 'PUB ' es palabra completa
    ("OFICINA ADMINISTRATIVA", None, "Comerciales", "oficina"),
    ("VENTA DE CHOCOLATES", None, "Comerciales", "almacen"),
    ("RESTAURANT", None, "Alcoholes", "alcohol"),                   # la capa Alcoholes manda
    ("ALGO RARO", None, "Comerciales", "comercio"),
])
def test_familia_por_codigo_sii_y_palabras(actividad, cod, capa, familia):
    assert CLAS.familia(actividad, cod, capa) == familia


@pytest.mark.parametrize("valor, esperado", [
    ("15/03/2015", "2015-03-15"), ("5-3-2015", "2015-03-05"), ("2015-03-15", "2015-03-15"),
    ("20150315", "2015-03-15"), (20150315, "2015-03-15"), (1426377600000, "2015-03-15"),
    ("", None), (None, None), ("31/02/2015", None), ("01/01/1850", None), ("01/01/2999", None), ("hola", None),
])
def test_fecha_de_inicio(valor, esperado):
    assert fecha_iso(valor) == esperado


@pytest.mark.parametrize("valor, esperado", [
    (561000, "561000"), (561000.0, "561000"), ("561000", "561000"), (" 4722 ", "4722"),
    (None, None), ("", None), ("56-10", None), (True, None), ("123456789", None),
])
def test_codigo_sii(valor, esperado):
    assert codigo_sii(valor) == esperado


def test_antiguedad_solo_con_minimo_de_patentes():
    hoy = date(2026, 12, 1)
    fechas = [date(2016, 12, 1)] * 4 + [None]
    assert antiguedad(fechas, hoy, 5) is None
    r = antiguedad(fechas + [date(2020, 12, 1)], hoy, 5)
    assert r == {"mediana_anios": 10.0, "n": 5}


def test_industriales_piden_actividad_y_alcoholes_no_piden_campos_inexistentes():
    assert "actividad" in PATENTE_FIELDS_BY_LAYER["Industriales"]
    assert "cod_sii" not in PATENTE_FIELDS_BY_LAYER["Alcoholes"] and "subtipo_pa" not in PATENTE_FIELDS_BY_LAYER["Alcoholes"]
    for campos in PATENTE_FIELDS_BY_LAYER.values():
        assert not {"rol", "rut_negoci", "razon_soci", "total_paga", "fecha_pago"} & set(campos)


def test_normalizacion_convierte_codigo_y_fecha():
    rec = normalize_patente({"attributes": {"cod_sii": 561000, "fecha_inic": "15/03/2015", "rut_negoci": "1-9",
                                            "subtipo_pa": "MEF"}, "geometry": {"x": -70.7, "y": -33.5}}, "Comerciales")
    assert rec["cod_sii"] == "561000" and rec["fecha_inic"] == "2015-03-15" and "rut_negoci" not in rec


# ——— Sobre la base ———



def pat(dlat, actividad, subtipo="COMERCIALES", capa="Comerciales", cod=None, inicio=None, estado="VIGENTE"):
    return Patente.objects.create(capa=capa, subtipo_pa=subtipo, actividad=actividad, cod_sii=cod, fecha_inicio=inicio,
                                  direccion=f"CALLE {abs(int(dlat * 1e5))}", estado_pat=estado, anio="2026", semestre="2",
                                  geom=Point(LON, LAT + dlat, srid=4326))


@pytest.fixture
def barrio():
    cache.clear()
    pat(0.0003, "VENTA DE CHOCOLATES Y DULCES", cod="472100", inicio=date(2010, 1, 1))
    pat(0.0004, "OFICINA ADMINISTRATIVA", subtipo="MEF", cod="702000", inicio=date(2020, 1, 1))
    pat(0.0005, "BOTILLERIA", capa="Alcoholes", subtipo=None, inicio=date(2015, 1, 1))
    pat(0.0006, "FABRICA DE MUEBLES", capa="Industriales", subtipo="INDUSTRIALES", cod="310000")
    pat(0.0007, "VENTA DE SOPAIPILLAS", subtipo="AMBULANTE")
    pat(0.0008, "CONFITES", estado="BLOQUEDADA")
    # Comuna: 6 confiterías con 472100 (lejos del punto) para el código frecuente y la antigüedad
    for i in range(6):
        pat(0.05 + i * 0.001, "CONFITES Y BEBIDAS", cod="472100", inicio=date(2016, 1, 1))
    yield
    cache.clear()


@pytest.mark.django_db
def test_resumen_por_tipo_de_patente(barrio):
    r = comercio.resumen(LON, LAT, {"palabras_actividad": ["CONFITE"]}, 300, "confites_bebidas", hoy=date(2026, 12, 1))
    cats = {c["codigo"]: c for c in r["categorias"]}
    assert set(cats) == {"comercial", "mef", "alcoholes", "industrial", "ambulante"}
    assert cats["ambulante"]["visible_inicial"] is False
    assert r["total"] == 4 and r["puntos_total"] == 5        # el ambulante no suma; la bloqueada no aparece
    por_act = {p["a"]: p for p in r["puntos"]}
    assert por_act["OFICINA ADMINISTRATIVA"]["c"] == "mef" and por_act["OFICINA ADMINISTRATIVA"]["f"] == "oficina"
    assert por_act["BOTILLERIA"]["f"] == "alcohol" and por_act["FABRICA DE MUEBLES"]["f"] == "industria"
    assert por_act["VENTA DE SOPAIPILLAS"]["c"] == "ambulante"


@pytest.mark.django_db
def test_similar_por_codigo_sii_frecuente_del_rubro(barrio):
    """'VENTA DE CHOCOLATES' no contiene 'CONFITE', pero comparte el código SII que más usan las confiterías."""
    r = comercio.resumen(LON, LAT, {"palabras_actividad": ["CONFITE"]}, 300, "confites_bebidas", hoy=date(2026, 12, 1))
    assert r["codigos_sii_frecuentes"] == [{"codigo": "472100", "n": 6, "participacion": 1.0}]
    assert r["similares"] == 1 and r["ejemplos_similares"][0]["actividad"] == "VENTA DE CHOCOLATES Y DULCES"


@pytest.mark.django_db
def test_antiguedad_y_periodo(barrio):
    r = comercio.resumen(LON, LAT, {"palabras_actividad": ["CONFITE"]}, 300, "confites_bebidas", hoy=date(2026, 12, 1))
    assert r["antiguedad_similares"] is None                  # 1 similar con fecha: menos que el mínimo
    assert r["antiguedad_todas"] is None                      # 3 fechas en el radio: menos que el mínimo
    grande = comercio.resumen(LON, LAT, {"palabras_actividad": ["CONFITE"]}, 8000, "confites_bebidas", hoy=date(2026, 12, 1))
    assert grande["antiguedad_similares"] == {"mediana_anios": 10.9, "n": 7}
    assert r["periodo"] == {"anio": 2026, "semestre": 2}


@pytest.mark.django_db
def test_codigo_sii_y_fecha_no_salen_por_patente(barrio):
    r = comercio.resumen(LON, LAT, {"palabras_actividad": ["CONFITE"]}, 6000, "confites_bebidas", hoy=date(2026, 12, 1))
    por_punto = json.dumps([r["puntos"], r["ejemplos_similares"]], ensure_ascii=False)
    assert "472100" not in por_punto and "2010" not in por_punto and "702000" not in por_punto
    c = Client()
    api = json.dumps([c.get("/api/punto", {"lon": LON, "lat": LAT, "radio_m": 150}).json(),
                      c.get("/api/patentes", {"minlon": -70.8, "minlat": -33.6, "maxlon": -70.7, "maxlat": -33.4}).json()])
    assert "472100" not in api and "2010-01-01" not in api and "cod_sii" not in api


@pytest.mark.django_db
def test_panel_muestra_filtros_leyenda_y_datos_del_mapa(barrio, monkeypatch):
    monkeypatch.setattr(api_views, "cliente_gis", lambda: gis_falso(vias=[via_a(25)]))
    html = Client().get("/panel/informe/", {"lat": LAT, "lon": LON, "giro": "confites_bebidas"}).content.decode()
    assert 'data-categoria="ambulante" data-nombre="Ambulante" aria-pressed="false"' in html
    assert 'data-categoria="mef" data-nombre="Microempresa familiar" aria-pressed="true"' in html
    assert "¿Qué significa cada ícono?" in html and "Catastro de patentes del 2.º semestre de 2026" in html
    datos = json.loads(re.search(r'<script id="puntos-comercio" type="application/json">(.*?)</script>', html, re.S)[1])
    assert {"puntos", "familias"} <= set(datos) and all({"c", "f"} <= set(p) for p in datos["puntos"])
    assert all(f["icono"].startswith("i-r-") for f in datos["familias"])


@pytest.mark.django_db
def test_carga_guarda_codigo_y_fecha_de_industriales():
    def handler(request):
        if request.url.path.endswith("/1/query"):
            feats = [{"attributes": {"DIRECCION": "FABRICA 1", "estado_pat": "VIGENTE", "actividad": "FABRICA DE PAN",
                                     "cod_sii": 107100, "fecha_inic": "01/06/2012", "subtipo_pa": "INDUSTRIALES",
                                     "total_paga": 9999, "rut_negoci": "1-9"}, "geometry": {"x": -70.75, "y": -33.5}}]
        else:
            feats = []
        return httpx.Response(200, json={"features": feats})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        carga.cargar(c)
    p = Patente.objects.get(direccion="FABRICA 1")
    assert p.actividad == "FABRICA DE PAN" and p.cod_sii == "107100" and p.fecha_inicio == date(2012, 6, 1)
