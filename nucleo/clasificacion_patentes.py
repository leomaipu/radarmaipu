"""Clasificación de patentes para 'Comercio cercano': categoría (tipo de patente) y familia (rubro aproximado).

Reglas en config/prc/comercio_cercano.json. La familia sale de las palabras de la actividad (texto libre) y, si
ninguna calza, del código SII por prefijo (el más largo gana). Es una aproximación para dibujar el mapa:
no clasifica legalmente a nadie.
"""
from __future__ import annotations

from datetime import date
from statistics import median
from typing import Iterable

from .busqueda import normalizar


def contiene(actividad: str | None, palabras: Iterable[str]) -> bool:
    """Prefijo de palabra ('FARMAC' calza con 'FARMACIA'); si la clave termina en espacio, palabra completa."""
    texto = f" {normalizar(actividad)} "
    for p in palabras:
        clave = normalizar(p)
        if clave and (f" {clave} " in texto if p.endswith(" ") else f" {clave}" in texto):
            return True
    return False


class Clasificador:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.categorias = cfg["categorias"]
        self._por_capa_subtipo = {}
        for c in self.categorias:
            for s in c["subtipos"] or [None]:
                self._por_capa_subtipo[(c["capa"], s)] = c["codigo"]
        self.familias = {f["codigo"]: f for f in cfg["familias"]}
        self.familias[cfg["familia_por_defecto"]["codigo"]] = cfg["familia_por_defecto"]
        # (prefijo, familia) del más largo al más corto: '4722' (alcohol) gana sobre '472' (almacén).
        # Sin verificar la codificación SII del catastro, el rubro sale solo de las palabras de la actividad.
        self._prefijos = sorted(((p, f["codigo"]) for f in cfg["familias"] for p in f.get("sii", [])),
                                key=lambda x: -len(x[0])) if cfg.get("sii_verificado") else []

    def categoria(self, capa: str, subtipo: str | None) -> str:
        s = normalizar(subtipo) or None
        return (self._por_capa_subtipo.get((capa, s)) or self._por_capa_subtipo.get((capa, None))
                or self.cfg["categoria_por_defecto"])

    def familia(self, actividad: str | None, cod_sii: str | None, capa: str | None = None) -> str:
        if capa in self.cfg.get("familia_por_capa", {}):
            return self.cfg["familia_por_capa"][capa]
        # La actividad (texto declarado) manda; el código SII completa cuando las palabras no bastan. Así, un código
        # antiguo (CIIU3, p. ej. 552010 restaurante) no fuerza un rubro equivocado si la actividad lo dice.
        for f in self.cfg["familias"]:
            if contiene(actividad, f["palabras"]):
                return f["codigo"]
        if cod_sii:
            for prefijo, codigo in self._prefijos:
                if cod_sii.startswith(prefijo):
                    return codigo
        return self.cfg["familia_por_defecto"]["codigo"]

    def validar(self) -> list[str]:
        errores = []
        codigos = [c["codigo"] for c in self.categorias]
        if len(set(codigos)) != len(codigos):
            errores.append("categorías repetidas")
        if self.cfg["categoria_por_defecto"] not in codigos:
            errores.append("categoria_por_defecto desconocida")
        for capa, fam in self.cfg.get("familia_por_capa", {}).items():
            if fam not in self.familias:
                errores.append(f"familia_por_capa {capa}: familia desconocida {fam}")
        for f in self.cfg["familias"]:
            if not f["icono"].startswith("i-r-"):
                errores.append(f"{f['codigo']}: el ícono debe ser un símbolo i-r-*")
            if any(not p.isdigit() for p in f.get("sii", [])):
                errores.append(f"{f['codigo']}: prefijo SII no numérico")
        return errores


def anios_desde(inicio: date | None, hoy: date) -> float | None:
    if inicio is None or inicio > hoy:
        return None
    return (hoy - inicio).days / 365.25


def tramo_antiguedad(fechas: Iterable[date | None], hoy: date, cfg_ant: dict) -> dict | None:
    """Tramo ('entre 5 y 10 años') de la mediana de años de funcionamiento. Nunca una cifra exacta y solo con
    `minimo` fechas o más: una cifra exacta sobre pocos negocios permitiría reconocer a uno."""
    anios = [a for a in (anios_desde(f, hoy) for f in fechas) if a is not None]
    if len(anios) < cfg_ant["minimo"]:
        return None
    m = median(anios)
    tramo = next(t for t in cfg_ant["tramos"] if t["hasta"] is None or m < t["hasta"])
    return {"texto": tramo["texto"], "n": len(anios)}
