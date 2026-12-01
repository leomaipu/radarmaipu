"""Comercio cercano: tipos de patente, rubro aproximado, filtros y agregados (código SII y antigüedad)."""
import copy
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
from nucleo.clasificacion_patentes import Clasificador, tramo_antiguedad
from nucleo.ingest import codigo_sii, fecha_iso, normalize_patente
from nucleo.loader import PATENTE_FIELDS_BY_LAYER
from territorio import carga
from territorio.models import Patente

from .test_informe import LAT, LON, gis_falso, via_a

CFG = prc_config.cargar()["comercio_cercano"]
CLAS = Clasificador(CFG)
CLAS_SII = Clasificador({**CFG, "sii_verificado": True})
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
    assert CLAS_SII.familia(actividad, cod, capa) == familia


def test_sin_verificar_la_codificacion_sii_el_rubro_sale_solo_de_las_palabras():
    clas = Clasificador({**CFG, "sii_verificado": False})
    assert clas.familia("CUALQUIER COSA", "561000", "Comerciales") == "comercio"
    assert clas.familia("FUENTE DE SODA", "999999", "Comerciales") == "comida"


@pytest.mark.parametrize("cod, familia", [
    # Los más frecuentes del catastro (muestra del 2026-12-01)
    ("472101", "almacen"), ("561000", "comida"), ("960200", "belleza"), ("453000", "vehiculos"),
    ("452002", "vehiculos"), ("702000", "oficina"), ("829900", "oficina"), ("869091", "salud"),
    ("862022", "salud"), ("107100", "almacen"), ("477201", "salud"), ("477102", "vestuario"), ("433000", "hogar"),
    ("471990", "comercio"), ("477391", "comercio"), ("492300", "comercio"), ("960909", "comercio"),
])
def test_codigos_reales_del_catastro(cod, familia):
    assert CFG["sii_verificado"] is True
    assert CLAS.familia("SIN PALABRAS CLAVE", cod, "Comerciales") == familia


def test_las_palabras_de_la_actividad_mandan_sobre_codigos_antiguos():
    """552010 era 'restaurante' en la codificación antigua (CIIU3); con el prefijo 55 caería en alojamiento."""
    assert CLAS.familia("RESTAURANT", "552010", "Comerciales") == "comida"
    assert CLAS.familia("ALMACEN DE ABARROTES", "521111", "Comerciales") == "almacen"


def test_orden_de_familias_cuando_calzan_varias_palabras():
    assert CLAS.familia("ELABORACION Y VENTA DE PAN", "107100", "Comerciales") == "almacen"
    assert CLAS.familia("MINIMARKET Y BOTILLERIA", "472101", "Comerciales") == "alcohol"   # alcohol va antes
    assert CLAS.familia("PANTALONES", None, "Comerciales") != "almacen"                     # 'PAN ' es palabra completa


@pytest.mark.parametrize("valor, esperado", [
    ("15/03/2015", "2015-03-15"), ("5-3-2015", "2015-03-05"), ("2015-03-15", "2015-03-15"),
    ("20150315", "2015-03-15"), (20150315, "2015-03-15"), (1426377600000, "2015-03-15"),
    ("1426377600000", "2015-03-15"), ('="01/07/2007"', "2007-07-01"), ('="30/08/2012"', "2012-08-30"),
    (' = "01/01/1989" ', "1989-01-01"), ('="13/30/2012"', None), ('"=""01/07/2007"""', "2007-07-01"), ("", None), (None, None), ("31/02/2015", None), ("01/01/1850", None),
    ("01/01/2999", None), ("hola", None), (True, None),
])
def test_fecha_de_inicio(valor, esperado):
    assert fecha_iso(valor) == esperado


@pytest.mark.parametrize("valor, esperado", [
    (561000, "561000"), (561000.0, "561000"), ("561000", "561000"), ("62101", None), ("479100.0", "479100"),
    ("1", None), (1, None), (" 4722 ", None),
    (None, None), ("", None), ("56-10", None), (True, None), ("123456789", None),
])
def test_codigo_sii(valor, esperado):
    assert codigo_sii(valor) == esperado


def test_antiguedad_en_tramos_y_solo_con_minimo():
    hoy, cfg = date(2026, 12, 1), CFG["antiguedad"]
    assert cfg["minimo"] >= 10 and set(cfg["excluir_categorias"]) >= {"mef", "ambulante"}
    assert tramo_antiguedad([date(2016, 12, 1)] * 9 + [None], hoy, cfg) is None
    assert tramo_antiguedad([date(2015, 1, 1)] * 10, hoy, cfg) == {"texto": "más de 10 años", "n": 10}
    assert tramo_antiguedad([date(2019, 1, 1)] * 10, hoy, cfg)["texto"] == "entre 5 y 10 años"
    assert tramo_antiguedad([date(2026, 1, 1)] * 10, hoy, cfg)["texto"] == "menos de 2 años"


def test_industriales_piden_actividad_y_alcoholes_no_piden_campos_inexistentes():
    assert "actividad" in PATENTE_FIELDS_BY_LAYER["Industriales"]
    assert "cod_sii" not in PATENTE_FIELDS_BY_LAYER["Alcoholes"] and "subtipo_pa" not in PATENTE_FIELDS_BY_LAYER["Alcoholes"]
    for campos in PATENTE_FIELDS_BY_LAYER.values():
        assert not {"rol", "rut_negoci", "razon_soci", "total_paga", "fecha_pago"} & set(campos)


def test_normalizacion_convierte_codigo_y_fecha_sobre_el_valor_original():
    rec = normalize_patente({"attributes": {"cod_sii": 561000, "fecha_inic": "15/03/2015", "rut_negoci": "1-9",
                                            "subtipo_pa": "MEF"}, "geometry": {"x": -70.7, "y": -33.5}}, "Comerciales")
    assert rec["cod_sii"] == "561000" and rec["fecha_inic"] == "2015-03-15" and "rut_negoci" not in rec
    rec = normalize_patente({"attributes": {"cod_sii": "479100.0", "fecha_inic": 1426377600000},
                             "geometry": {"x": -70.7, "y": -33.5}}, "Comerciales")
    assert rec["cod_sii"] == "479100" and rec["fecha_inic"] == "2015-03-15"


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
    pat(0.0006, "FABRICA DE ENVASES", capa="Industriales", subtipo="INDUSTRIALES", cod="222000")
    pat(0.0007, "VENTA DE SOPAIPILLAS", subtipo="AMBULANTE")
    pat(0.0008, "CONFITES", estado="BLOQUEDADA")
    # Comuna: 10 confiterías con 472100 (lejos del punto) para el código frecuente y la antigüedad del rubro
    for i in range(10):
        pat(0.05 + i * 0.001, "CONFITES Y BEBIDAS", cod="472100", inicio=date(2016, 1, 1))
    # MEF del rubro con fecha: no deben contar para la antigüedad (persona natural)
    for i in range(5):
        pat(0.07 + i * 0.001, "CONFITES CASEROS", subtipo="MEF", cod="472100", inicio=date(2025, 6, 1))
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
    assert por_act["BOTILLERIA"]["f"] == "alcohol" and por_act["FABRICA DE ENVASES"]["f"] == "industria"
    assert por_act["VENTA DE SOPAIPILLAS"]["c"] == "ambulante"


@pytest.mark.django_db
def test_similar_por_codigo_sii_frecuente_del_rubro(barrio):
    """'VENTA DE CHOCOLATES' no contiene 'CONFITE', pero comparte el código SII que más usan las confiterías."""
    r = comercio.resumen(LON, LAT, {"palabras_actividad": ["CONFITE"]}, 300, "confites_bebidas", hoy=date(2026, 12, 1))
    assert r["codigos_sii_frecuentes"] == [{"codigo": "472100", "n": 15, "participacion": 1.0}]
    assert r["similares"] == 1 and r["ejemplos_similares"][0]["actividad"] == "VENTA DE CHOCOLATES Y DULCES"


@pytest.mark.django_db
def test_antiguedad_del_rubro_en_la_comuna_y_periodo(barrio, monkeypatch):
    original = prc_config.cargar
    apagada = copy.deepcopy(original())
    apagada["comercio_cercano"]["antiguedad"]["fecha_verificada"] = False
    monkeypatch.setattr(prc_config, "cargar", lambda: apagada)
    r = comercio.resumen(LON, LAT, {"palabras_actividad": ["CONFITE"]}, 300, "confites_bebidas", hoy=date(2026, 12, 1))
    assert r["antiguedad_rubro"] is None                      # interruptor apagado: no se muestra
    assert r["periodo"] == {"anio": 2026, "semestre": 2}
    monkeypatch.setattr(prc_config, "cargar", original)
    assert prc_config.cargar()["comercio_cercano"]["antiguedad"]["fecha_verificada"] is True
    cache.clear()
    r = comercio.resumen(LON, LAT, {"palabras_actividad": ["CONFITE"]}, 300, "confites_bebidas", hoy=date(2026, 12, 1))
    # Toda la comuna (no el radio), sin las 5 MEF: 10 confiterías de 2016 + 1 de 2010 -> más de 10 años
    assert r["antiguedad_rubro"] == {"texto": "más de 10 años", "n": 11}
    monkeypatch.setattr(api_views, "cliente_gis", lambda: gis_falso(vias=[via_a(25)]))
    html = Client().get("/panel/informe/", {"lat": LAT, "lon": LON, "giro": "confites_bebidas"}).content.decode()
    assert "antigüedad típica (mediana) de los negocios de este rubro está en el tramo <strong>más de 10 años</strong>" in html
    # Mover el punto no cambia el dato: no permite aislar a un negocio
    lejos = comercio.resumen(LON + 0.05, LAT, {"palabras_actividad": ["CONFITE"]}, 300, "confites_bebidas", hoy=date(2026, 12, 1))
    assert lejos["antiguedad_rubro"] == r["antiguedad_rubro"]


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
