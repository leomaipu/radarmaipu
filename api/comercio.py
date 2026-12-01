"""Comercio cercano: patentes vigentes en un radio, por tipo de patente y rubro, y señales agregadas del rubro.

Lo que se entrega por punto: posición, actividad, dirección, tipo de patente, rubro aproximado y si es de rubro
similar. El código SII y la fecha de inicio solo se usan agregados (códigos frecuentes del rubro y antigüedad
mediana con un mínimo de patentes): nunca salen por patente.
"""
from __future__ import annotations

from collections import Counter
from datetime import date

from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.core.cache import cache
from django.db.models import Max

from nucleo import prc_config, vocabulario_catastro
from nucleo.clasificacion_patentes import Clasificador, antiguedad, contiene
from nucleo.dominios import cargar as dominios
from territorio.models import CargaGIS, Patente

def clasificador() -> Clasificador:
    return Clasificador(prc_config.cargar()["comercio_cercano"])


def _version_catastro() -> str:
    """Cambia con cada carga del GIS: invalida los agregados en caché."""
    ultima = CargaGIS.objects.filter(fase="lista").values_list("id", flat=True).first()
    return str(ultima or Patente.objects.count())


def patentes_cerca(lon: float, lat: float, radio_m: float):
    pt = Point(lon, lat, srid=4326)
    ocultos = dominios()["estados_ocultos"]
    return (Patente.objects.filter(geom__dwithin=(pt, D(m=radio_m)))
            .exclude(estado_pat__in=ocultos)
            .annotate(dist=Distance("geom", pt)).order_by("dist"))


def periodo_catastro() -> dict | None:
    """Año y semestre más recientes del catastro (los campos vienen como texto en una capa y número en otras)."""
    clave = f"periodo_catastro:{_version_catastro()}"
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


def codigos_frecuentes(codigo_giro: str, palabras: list[str], cfg_sii: dict) -> list[dict]:
    """Códigos SII más frecuentes entre las patentes de la comuna cuya actividad calza con el giro (agregado)."""
    if not palabras:
        return []
    clave = f"codigos_giro:{codigo_giro}:{_version_catastro()}"
    datos = cache.get(clave)
    if datos is None:
        conteo = Counter()
        ocultos = dominios()["estados_ocultos"]
        for actividad, cod in (Patente.objects.exclude(estado_pat__in=ocultos)
                               .exclude(cod_sii__isnull=True).values_list("actividad", "cod_sii").iterator()):
            if contiene(actividad, palabras):
                conteo[cod] += 1
        datos = vocabulario_catastro.codigos_frecuentes(conteo, sum(conteo.values()), cfg_sii)
        cache.set(clave, datos, 86400)
    return datos


def resumen(lon: float, lat: float, giro: dict, radio_m: float, codigo_giro: str = "", maximo: int = 12,
            max_puntos: int = 600, hoy: date | None = None) -> dict:
    cfg = prc_config.cargar()["comercio_cercano"]
    clas = Clasificador(cfg)
    hoy = hoy or date.today()
    palabras = giro.get("palabras_actividad") or []
    frecuentes = codigos_frecuentes(codigo_giro, palabras, cfg["codigos_sii"]) if codigo_giro else []
    codigos_similares = {c["codigo"] for c in frecuentes}
    cats = {c["codigo"]: c for c in cfg["categorias"]}
    por_categoria: Counter = Counter()
    total, similares, puntos, fechas_todas, fechas_similares = 0, [], [], [], []
    for p in patentes_cerca(lon, lat, radio_m):
        cat = clas.categoria(p.capa, p.subtipo_pa)
        fam = clas.familia(p.actividad, p.cod_sii, p.capa)
        similar = bool(palabras) and (contiene(p.actividad, palabras) or (p.cod_sii in codigos_similares))
        por_categoria[cat] += 1
        if cats[cat]["en_total"]:
            total += 1
            fechas_todas.append(p.fecha_inicio)
            if similar:
                similares.append(p)
                fechas_similares.append(p.fecha_inicio)
        if len(puntos) < max_puntos:
            puntos.append({"lon": round(p.geom.x, 6), "lat": round(p.geom.y, 6), "s": similar, "c": cat, "f": fam,
                           "a": (p.actividad or "Sin actividad registrada")[:80], "d": p.direccion or ""})
    minimo = cfg["antiguedad_minimo"]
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
        "antiguedad_similares": antiguedad(fechas_similares, hoy, minimo) if palabras else None,
        "antiguedad_todas": antiguedad(fechas_todas, hoy, minimo),
        "codigos_sii_frecuentes": frecuentes,
        "periodo": periodo,
        "puntos": puntos,
        "puntos_total": sum(por_categoria.values()),
        "nota": cfg["nota"],
    }
