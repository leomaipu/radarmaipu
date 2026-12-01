"""Whitelist de campos por capa. Solo estos campos se cargan y se exponen.

Campos personales (RUT, razón social, representante, direcciones personales)
quedan fuera por diseño: no están en la lista blanca, así que nunca entran a la base.
"""
from __future__ import annotations

# Campos de patentes que pueden exponerse públicamente.
# DIRECCION: dirección del negocio, aprobada por Jurídico el 2026-11-03.
PATENTE_PUBLIC_FIELDS = (
    "DIRECCION",
    "estado_pat",
    "tipo_paten",
    "subtipo_pa",
    "actividad",
    "Año",
    "semestre",
    "Status",
    "Score",
    "Match_type",
    # cod_sii y fecha_inic: aprobados por la Municipalidad (2026-12-01) solo para uso agregado y para derivar
    # el rubro aproximado de cada punto. Ninguna salida pública los entrega por patente.
    "cod_sii",
    "fecha_inic",
)

# Campos personales conocidos: deben ser excluidos siempre.
PERSONAL_FIELDS = frozenset({
    "rut_negoci", "razon_soci", "rut_rep_le", "nombre_rep", "direc_rep_",
    "direc_nego", "Match_addr", "ARC_Single", "rol_neg", "clave", "rol",
    "fecha_emis", "fecha_pago", "total_paga", "total_emis", "sucursal",
})

CALLE_PUBLIC_FIELDS = ("CLASE", "NOMBRE", "SUF_DIREC")

# Barrios: solo nombre e identificador. Los indicadores demográficos de la misma capa
# no se exponen por ahora.
BARRIO_PUBLIC_FIELDS = ("BARRIO", "ID_BARRIO")


def filter_attributes(attributes: dict, allowed: tuple[str, ...]) -> dict:
    """Devuelve solo los atributos permitidos. Nunca devuelve campos personales."""
    return {k: attributes[k] for k in allowed if k in attributes and k not in PERSONAL_FIELDS}
