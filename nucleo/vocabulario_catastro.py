"""Vocabulario del catastro: palabras con que las patentes reales describen cada giro.

Si el vecino escribe "chocolate" y ningún giro lo menciona, pero en el catastro las patentes que calzan con
"Confites" dicen "VENTA DE CONFITES Y CHOCOLATES", la raíz 'chocolat' queda asociada a ese giro.

Una patente calza con un giro por sus palabras de actividad (giros.json) o por un código SII frecuente del giro.
Una palabra queda en el vocabulario de un giro si aparece en al menos `min_patentes` patentes del giro y si al
menos `min_precision` de sus apariciones (entre patentes asociadas a algún giro) son de ese giro: así quedan fuera
las palabras comunes como "venta" o "menor". Solo se usan textos de actividad y códigos, agregados.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Iterable

from .buscador_giros import raices, sin_tildes
from .busqueda import normalizar


def _claves(palabras: list[str]) -> list[tuple[str, bool]]:
    return [(normalizar(p), p.endswith(" ")) for p in palabras if normalizar(p)]


def _calza(texto_norm: str, claves: list[tuple[str, bool]]) -> bool:
    t = f" {texto_norm} "
    return any((f" {c} " in t) if completa else (f" {c}" in t) for c, completa in claves)


def codigos_frecuentes(conteo: Counter, total: int, cfg_sii: dict) -> list[dict]:
    if not total:
        return []
    return [{"codigo": c, "n": n, "participacion": round(n / total, 3)}
            for c, n in conteo.most_common(cfg_sii["max"])
            if n >= cfg_sii["min_patentes"] and n / total >= cfg_sii["min_participacion"]]


def calcular(registros: Iterable[tuple[str | None, str | None]], giros: dict, vacias: Iterable[str], cfg_cat: dict,
             cfg_sii: dict) -> dict[str, dict[str, str]]:
    """{giro: {raíz: palabra}} a partir de (actividad, cod_sii) de las patentes visibles."""
    vacias = frozenset(sin_tildes(v) for v in [*vacias, *cfg_cat.get("palabras_excluidas", [])])
    regs = [(normalizar(a), a, c) for a, c in registros if a]
    claves = {g: _claves(d.get("palabras_actividad") or []) for g, d in giros.items()}
    # 1.ª pasada: giros por palabras y códigos SII frecuentes de cada giro
    por_palabra = [{g for g, cl in claves.items() if cl and _calza(t, cl)} for t, _, _ in regs]
    conteo_cod: dict[str, Counter] = defaultdict(Counter)
    for gs, (_, _, cod) in zip(por_palabra, regs):
        for g in gs:
            if cod:
                conteo_cod[g][cod] += 1
    frecuentes = {g: {x["codigo"] for x in codigos_frecuentes(c, sum(c.values()), cfg_sii)} for g, c in conteo_cod.items()}
    # 2.ª pasada: palabras por giro
    por_giro: dict[str, Counter] = defaultdict(Counter)
    total: Counter = Counter()
    superficie: dict[str, Counter] = defaultdict(Counter)
    for gs, (_, original, cod) in zip(por_palabra, regs):
        gs = gs | {g for g, cods in frecuentes.items() if cod and cod in cods}
        # La precisión se mide contra TODAS las patentes con la palabra, también las que no calzan con ningún giro.
        palabras = [p for p in sin_tildes(original).split() if len(p) >= cfg_cat["largo_minimo"]]
        vistas = {}
        for p in palabras:
            for r in raices(p, vacias):
                if len(r) >= cfg_cat["largo_minimo"] - 1:
                    vistas.setdefault(r, p)
        asignable = bool(gs) and len(gs) <= cfg_cat["max_giros_por_patente"]
        for r, p in vistas.items():
            total[r] += 1
            if not asignable:
                continue
            superficie[r][p] += 1
            for g in gs:
                por_giro[g][r] += 1
    salida: dict[str, dict[str, str]] = {}
    for g, cnt in por_giro.items():
        elegidas = [(r, n) for r, n in cnt.items()
                    if n >= cfg_cat["min_patentes"] and n / total[r] >= cfg_cat["min_precision"]]
        elegidas.sort(key=lambda x: -x[1])
        salida[g] = {r: superficie[r].most_common(1)[0][0] for r, _ in elegidas[: cfg_cat["max_palabras_por_giro"]]}
    return {g: v for g, v in salida.items() if v}
