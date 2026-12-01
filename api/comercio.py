"""Comercio cercano: patentes vigentes en un radio, por tipo de patente y rubro, y señales agregadas del rubro.

Por punto se entrega: posición, actividad, dirección, tipo de patente, rubro aproximado y si es de rubro
similar. El código SII y la fecha de inicio nunca salen por patente: solo se usan a nivel de comuna (códigos
SII frecuentes del rubro y tramo de antigüedad, con mínimo de patentes y sin personas naturales).
"""
from __future__ import annotations

from collections import Counter
from datetime import date

from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.core.cache import cache

from nucleo import prc_config, vocabulario_catastro
from nucleo.clasificacion_patentes import Clasificador, contiene, tramo_antiguedad
from nucleo.dominios import cargar as dominios
from territorio.models import CargaGIS, Patente


def patentes_cerca(lon: float, lat: float, radio_m: float):
    pt = Point(lon, lat, srid=4326)
    ocultos = dominios()["estados_ocultos"]
    return (Patente.objects.filter(geom__dwithin=(pt, D(m=radio_m)))
            .exclude(estado_pat__in=ocultos)
            .annotate(dist=Distance("geom", pt)).order_by("dist"))


def periodo_catastro() -> dict | None:
    """Año y semestre más recientes del catastro (los campos vienen como texto en una capa y número en otras)."""
    clave = f"periodo_catastro:{CargaGIS.version_vigente()}"
    datos = cache.get(clave)
    if datos is None:
        anios = [a for a in Patente.objects.values_list("anio", flat=True).distinct() if str(a or "").isdigit()]
        datos = {}
        if anios:
            anio = max(anios, key=int)
            sems = [s for s in Patente.objects.filter(anio=anio).values_list("semestre", flat=True).distinct()
                    if str(s or "").isdigit()]
            datos = {"anio": int(anio), "semestre": max(int(s) for s in sems) if sems else None}
        cache.set(clave, datos, 86400)
    return datos or None


def agregados_rubro(codigo_giro: str, palabras: list[str], cfg: dict, hoy: date) -> dict:
    """Señales del rubro en toda la comuna: códigos SII frecuentes y tramo de antigüedad (en caché por carga)."""
    vacio = {"codigos_sii": [], "antiguedad": None}
    if not palabras:
        return vacio
    clave = f"rubro:{codigo_giro}:{hoy.year}:{CargaGIS.version_vigente()}"
    datos = cache.get(clave)
    if datos is None:
        clas, cfg_ant = Clasificador(cfg), cfg["antiguedad"]
        conteo, filas = Counter(), []
        ocultos = dominios()["estados_ocultos"]
        for actividad, cod, capa, sub, inicio in (Patente.objects.exclude(estado_pat__in=ocultos)
                                                 .values_list("actividad", "cod_sii", "capa", "subtipo_pa", "fecha_inicio")
                                                 .iterator()):
            filas.append((actividad, cod, capa, sub, inicio))
            if cod and contiene(actividad, palabras):
                conteo[cod] += 1
        codigos = vocabulario_catastro.codigos_frecuentes(conteo, sum(conteo.values()), cfg["codigos_sii"])
        similares_cod = {c["codigo"] for c in codigos}
        antig = None
        if cfg_ant["fecha_verificada"]:
            fechas = [ini for act, cod, capa, sub, ini in filas
                      if clas.categoria(capa, sub) not in cfg_ant["excluir_categorias"]
                      and (contiene(act, palabras) or (cod and cod in similares_cod))]
            antig = tramo_antiguedad(fechas, hoy, cfg_ant)
        datos = {"codigos_sii": codigos, "antiguedad": antig}
        cache.set(clave, datos, 86400)
    return datos


def resumen(lon: float, lat: float, giro: dict, radio_m: float, codigo_giro: str = "", maximo: int = 12,
            max_puntos: int = 600, hoy: date | None = None) -> dict:
    cfg = prc_config.cargar()["comercio_cercano"]
    clas = Clasificador(cfg)
    hoy = hoy or date.today()
    palabras = giro.get("palabras_actividad") or []
    rubro = agregados_rubro(codigo_giro, palabras, cfg, hoy) if codigo_giro else {"codigos_sii": [], "antiguedad": None}
    codigos_similares = {c["codigo"] for c in rubro["codigos_sii"]}
    cats = {c["codigo"]: c for c in cfg["categorias"]}
    por_categoria: Counter = Counter()
    total, similares, puntos = 0, [], []
    for p in patentes_cerca(lon, lat, radio_m):
        cat = clas.categoria(p.capa, p.subtipo_pa)
        fam = clas.familia(p.actividad, p.cod_sii, p.capa)
        similar = bool(palabras) and (contiene(p.actividad, palabras) or (p.cod_sii in codigos_similares))
        por_categoria[cat] += 1
        if cats[cat]["en_total"]:
            total += 1
            if similar:
                similares.append(p)
        if len(puntos) < max_puntos:
            puntos.append({"lon": round(p.geom.x, 6), "lat": round(p.geom.y, 6), "s": similar, "c": cat, "f": fam,
                           "a": (p.actividad or "Sin actividad registrada")[:80], "d": p.direccion or ""})
    periodo = periodo_catastro()
    return {
        "radio_m": radio_m,
        "total": total,
        "similares": len(similares) if palabras else None,
        "criterio_similar": palabras or None,
        "categorias": [{"codigo": c["codigo"], "nombre": c["nombre"], "n": por_categoria[c["codigo"]],
                        "visible_inicial": c["visible_inicial"], "en_total": c["en_total"]}
                       for c in cfg["categorias"] if por_categoria[c["codigo"]]],
        "familias": sorted(({"codigo": f, "nombre": clas.familias[f]["nombre"], "icono": clas.familias[f]["icono"]}
                            for f in {p["f"] for p in puntos}), key=lambda x: x["nombre"]),
        "ejemplos_similares": [{"actividad": p.actividad, "direccion": p.direccion, "distancia_m": round(p.dist.m, 1),
                                "lon": p.geom.x, "lat": p.geom.y, "categoria": cats[clas.categoria(p.capa, p.subtipo_pa)]["nombre"]}
                               for p in similares[:maximo]],
        "antiguedad_rubro": rubro["antiguedad"],
        "codigos_sii_frecuentes": rubro["codigos_sii"],
        "periodo": periodo,
        "puntos": puntos,
        "puntos_total": sum(por_categoria.values()),
        "nota": cfg["nota"],
    }
