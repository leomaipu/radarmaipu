"""Arma el buscador de giros del proceso (composición): modo semántico si hay Ollama configurado, si no léxico."""
from __future__ import annotations

import threading
import time

from django.conf import settings
from django.db import DatabaseError

from nucleo import prc_config
from nucleo.buscador_giros import BuscadorGiros
from nucleo.ollama import OllamaEmbebedor

_buscador: BuscadorGiros | None = None
_version: str | None = None
_revisado_en = 0.0
REVISAR_CADA_S = 60  # cada cuánto se mira si hubo una carga nueva del GIS (vocabulario del catastro)
_candado = threading.Lock()


def crear(cfg: dict | None = None, url: str | None = None, modelo: str | None = None,
          forzar_semantico: bool = False) -> BuscadorGiros:
    """Con `semantico.activo=false` (modo sombra) los vecinos reciben el modo léxico aunque Ollama esté
    instalado; `forzar_semantico` lo usa igual (comando de evaluación y calibración)."""
    cfg = cfg or prc_config.cargar()
    cb = cfg["buscador_giros"]
    url = settings.RADAR["OLLAMA_URL"] if url is None else url
    embebedor = None
    if url and (cb["semantico"].get("activo") or forzar_semantico):
        cs = cb["semantico"]
        embebedor = OllamaEmbebedor(url, modelo or settings.RADAR["OLLAMA_MODELO"] or cs["modelo"],
                                    cs["timeout_s"], cs["pausa_tras_falla_s"], cs["timeout_indexacion_s"])
    return BuscadorGiros(cfg["giros"]["giros"], cb, embebedor, vocabulario=_vocabulario())


def _vocabulario() -> dict[str, dict[str, str]]:
    """Vocabulario del catastro (se recalcula en cada carga del GIS). Sin base o sin carga: vacío."""
    try:
        from territorio import vocabulario
        return vocabulario.leer()
    except DatabaseError:
        return {}


def _version_catastro() -> str:
    try:
        from territorio.models import CargaGIS
        return CargaGIS.version_vigente()
    except DatabaseError:
        return "sin-base"


def buscador() -> BuscadorGiros:
    """Uno por proceso. Se reconstruye si hubo una carga nueva del GIS (otro proceso, p. ej. el cron), para
    tomar el vocabulario del catastro recalculado."""
    global _buscador, _version, _revisado_en
    with _candado:
        ahora = time.monotonic()
        if _buscador is not None and ahora - _revisado_en < REVISAR_CADA_S:
            return _buscador
        _revisado_en = ahora
        version = _version_catastro()
        if _buscador is None or version != _version:
            _buscador, _version = crear(), version
            _buscador.preparar()  # arma el índice semántico en segundo plano, si hay Ollama
        return _buscador


def reiniciar() -> None:
    """Para pruebas o tras cambiar la configuración."""
    global _buscador, _version, _revisado_en
    with _candado:
        _buscador, _version, _revisado_en = None, None, 0.0
