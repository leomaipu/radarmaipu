"""Vocabulario del catastro: el buscador aprende cómo describen las patentes reales cada giro."""
import pytest
from django.contrib.gis.geos import Point

from api import buscador as buscador_mod
from nucleo import prc_config, vocabulario_catastro
from nucleo.buscador_giros import BuscadorGiros
from territorio import vocabulario
from territorio.models import Patente, VocabularioGiro

CFG = prc_config.cargar()
GIROS = CFG["giros"]["giros"]
CB = CFG["buscador_giros"]
SII = CFG["comercio_cercano"]["codigos_sii"]

REGISTROS = (
    [("VENTA DE CONFITES Y CHOCOLATES", "472100")] * 4          # confites -> 'chocolat'
    + [("VENTA DE ALFAJORES FINOS", "472100")] * 3               # sin 'CONFITE', pero con el código frecuente
    + [("VENTA DE CONFITES", "472100")] * 3
    + [("VENTA DE ROPA AMERICANA", "477100")] * 5               # vestuario: 'venta' es común a todos
    + [("CONFITES Y BAZAR Y PELUQUERIA Y FERRETERIA", None)] * 5  # calza con demasiados giros: se descarta
)


def vocab():
    return vocabulario_catastro.calcular(REGISTROS, GIROS, CB["palabras_vacias"], CB["catastro"], SII)


def test_palabras_propias_del_giro_y_por_codigo_sii():
    v = vocab()
    assert "chocolat" in v["confites_bebidas"] and v["confites_bebidas"]["chocolat"] == "chocolates"
    assert any(p == "alfajores" for p in v["confites_bebidas"].values())   # entró por el código SII frecuente
    assert "american" in v.get("vestuario_calzado", {})


def test_palabras_comunes_o_ambiguas_quedan_fuera():
    v = vocab()
    todas = {r for palabras in v.values() for r in palabras}
    assert "vent" not in todas                          # 'venta' aparece en varios giros: baja precisión
    assert not any("ferreter" in r for r in v.get("confites_bebidas", {}))   # patente ambigua descartada


def test_minimo_de_patentes():
    v = vocabulario_catastro.calcular([("CONFITES Y TURRONES", None)] * 2, GIROS, CB["palabras_vacias"],
                                      CB["catastro"], SII)
    assert "turron" not in v.get("confites_bebidas", {})


def test_el_buscador_encuentra_chocolate():
    sin = BuscadorGiros(GIROS, CB).buscar("alfajores")
    assert sin.sugerencias == []
    con = BuscadorGiros(GIROS, CB, vocabulario=vocab())
    res = con.buscar("alfajores")
    assert res.sugerencias[0].codigo == "confites_bebidas" and res.sugerencias[0].frase == "alfajores"
    # 'chocolate' lo resuelven los ejemplos (reporte de la Municipalidad), con o sin catastro
    assert BuscadorGiros(GIROS, CB).buscar("chocolate").sugerencias[0].codigo == "confites_bebidas"


@pytest.mark.django_db
def test_recalcular_y_leer_desde_la_base():
    for actividad, cod in REGISTROS:
        Patente.objects.create(capa="Comerciales", actividad=actividad, cod_sii=cod, estado_pat="VIGENTE",
                               geom=Point(-70.76, -33.5, srid=4326))
    Patente.objects.create(capa="Comerciales", actividad="CONFITES Y GOLOSINAS", estado_pat="BLOQUEDADA")
    n = vocabulario.recalcular()
    assert n == VocabularioGiro.objects.count() > 0
    assert vocabulario.leer()["confites_bebidas"]["chocolat"] == "chocolates"
    buscador_mod.reiniciar()
    try:
        b = buscador_mod.crear(url="")
        assert b.buscar("alfajores").sugerencias[0].codigo == "confites_bebidas"
    finally:
        buscador_mod.reiniciar()


def test_palabras_excluidas_no_entran():
    regs = [("CONFITES Y CHOCOLATES LTDA", None)] * 5
    v = vocabulario_catastro.calcular(regs, GIROS, CB["palabras_vacias"], CB["catastro"], SII)
    assert "ltda" not in v["confites_bebidas"] and "chocolat" in v["confites_bebidas"]


def test_la_precision_cuenta_patentes_que_no_calzan_con_ningun_giro():
    """'premium' aparece 3 veces en confites y 10 en patentes sin giro: no es propia de confites."""
    regs = [("CONFITES PREMIUM", None)] * 3 + [("ARRIENDO PREMIUM DE ESPACIOS", None)] * 10
    v = vocabulario_catastro.calcular(regs, GIROS, CB["palabras_vacias"], CB["catastro"], SII)
    assert "premium" not in v.get("confites_bebidas", {})


@pytest.mark.django_db
def test_el_buscador_se_reconstruye_cuando_hay_una_carga_nueva(monkeypatch):
    from territorio.models import CargaGIS
    buscador_mod.reiniciar()
    try:
        primero = buscador_mod.buscador()
        assert buscador_mod.buscador() is primero
        CargaGIS.objects.create(fase="lista_sin_regeocodificar")   # el cron semanal deja esta fase
        monkeypatch.setattr(buscador_mod, "REVISAR_CADA_S", 0)
        assert buscador_mod.buscador() is not primero
    finally:
        buscador_mod.reiniciar()
