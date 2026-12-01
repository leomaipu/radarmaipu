"""Recalcula y lee el vocabulario del catastro por giro (ver nucleo/vocabulario_catastro.py)."""
from __future__ import annotations

from django.db import transaction

from nucleo import prc_config, vocabulario_catastro
from nucleo.dominios import cargar as dominios

from .models import Patente, VocabularioGiro


def recalcular() -> int:
    cfg = prc_config.cargar()
    cb = cfg["buscador_giros"]
    registros = (Patente.objects.exclude(estado_pat__in=dominios()["estados_ocultos"])
                 .values_list("actividad", "cod_sii").iterator())
    vocab = vocabulario_catastro.calcular(registros, cfg["giros"]["giros"], cb["palabras_vacias"], cb["catastro"],
                                          cfg["comercio_cercano"]["codigos_sii"])
    filas = [VocabularioGiro(giro=g, raiz=r, palabra=p) for g, v in vocab.items() for r, p in v.items()]
    with transaction.atomic():
        VocabularioGiro.objects.all().delete()
        VocabularioGiro.objects.bulk_create(filas, batch_size=2000)
    return len(filas)


def leer() -> dict[str, dict[str, str]]:
    salida: dict[str, dict[str, str]] = {}
    for g, r, p in VocabularioGiro.objects.values_list("giro", "raiz", "palabra"):
        salida.setdefault(g, {})[r] = p
    return salida
