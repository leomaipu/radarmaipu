"""Normalización de features de ArcGIS a registros propios. Solo usa la lista blanca."""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

from .dominios import descripcion_clase, descripcion_status, estado_normalizado
from .normalize import clean_text
from .privacy import BARRIO_PUBLIC_FIELDS, CALLE_PUBLIC_FIELDS, PATENTE_PUBLIC_FIELDS, filter_attributes


_FECHA_DMY = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")
_FECHA_YMD = re.compile(r"^(\d{4})-?(\d{2})-?(\d{2})")


def fecha_iso(valor) -> str | None:
    """Fecha de inicio de la patente en formato ISO. Acepta dd/mm/aaaa (confirmado con la muestra del GIS del
    2026-12-01: hay valores como 30/08/2012), también envuelta como fórmula de planilla ='"01/07/2007"' tal como
    la publica el GIS, dd-mm-aaaa, aaaa-mm-dd, aaaammdd y milisegundos de época (como número o como texto).
    Devuelve None si no es una fecha plausible."""
    if valor is None or valor == "" or isinstance(valor, bool):
        return None
    if isinstance(valor, str):
        valor = valor.strip().lstrip("=").strip().strip('"').strip("'").strip()
    if isinstance(valor, str) and valor.strip().lstrip("-").isdigit() and len(valor.strip()) >= 11:
        valor = int(valor.strip())  # milisegundos de época escritos como texto
    try:
        if isinstance(valor, (int, float)):
            d = datetime.fromtimestamp(valor / 1000, tz=timezone.utc).date() if abs(valor) > 10**10 else None
            if d is None and 19000101 <= valor <= 21001231:
                d = date(int(valor) // 10000, int(valor) // 100 % 100, int(valor) % 100)
        else:
            texto = str(valor).strip()
            m = _FECHA_DMY.match(texto)
            if m:
                d = date(int(m[3]), int(m[2]), int(m[1]))
            else:
                m = _FECHA_YMD.match(texto)
                d = date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except (ValueError, OverflowError, OSError):
        return None
    if d is None or not (date(1900, 1, 1) <= d <= date.today()):
        return None
    return d.isoformat()


def codigo_sii(valor) -> str | None:
    """Código de actividad económica del SII como texto de dígitos (la capa Industriales lo publica como número)."""
    if valor is None or isinstance(valor, bool):
        return None
    texto = str(int(valor)) if isinstance(valor, float) and valor.is_integer() else str(valor).strip()
    if texto.endswith(".0") and texto[:-2].isdigit():  # "479100.0": número guardado como texto
        texto = texto[:-2]
    # El SII usa códigos de 6 dígitos (CIIU4.CL); se aceptan 5 por si se perdió un cero inicial al guardarlo como
    # número. Valores como "1" (1.167 patentes en la muestra del 2026-12-01) son marcadores, no códigos.
    return texto if texto.isdigit() and 5 <= len(texto) <= 6 else None


def normalize_calle(feature: dict) -> dict | None:
    geom = feature.get("geometry") or {}
    paths = geom.get("paths") or []
    if not paths:
        return None
    coords = [(x, y) for x, y in paths[0]]  # ya en 4326 (outSR=4326)
    attrs = filter_attributes(feature.get("attributes", {}), CALLE_PUBLIC_FIELDS)
    attrs = {k: clean_text(v) for k, v in attrs.items()}
    attrs["CLASE_DESC"] = descripcion_clase(attrs.get("CLASE"))
    return {**attrs, "path": coords}


def normalize_barrio(feature: dict) -> dict | None:
    attrs = filter_attributes(feature.get("attributes", {}), BARRIO_PUBLIC_FIELDS)
    nombre = clean_text(attrs.get("BARRIO"))
    if nombre is None or attrs.get("ID_BARRIO") is None:
        return None
    return {"BARRIO": nombre, "ID_BARRIO": int(attrs["ID_BARRIO"])}  # el GIS lo publica como double


def normalize_patente(feature: dict, layer: str) -> dict | None:
    geom = feature.get("geometry") or {}
    if "x" not in geom or "y" not in geom:
        return None
    crudos = filter_attributes(feature.get("attributes", {}), PATENTE_PUBLIC_FIELDS)
    attrs = {k: clean_text(v) for k, v in crudos.items()}
    # Código y fecha se interpretan sobre el valor original (número o texto), no sobre el texto limpio.
    attrs["cod_sii"] = codigo_sii(crudos.get("cod_sii"))
    attrs["fecha_inic"] = fecha_iso(crudos.get("fecha_inic"))
    attrs["estado_normalizado"] = estado_normalizado(attrs.get("estado_pat"))
    attrs["Status_DESC"] = descripcion_status(attrs.get("Status"))
    # ArcGIS entrega x/y = "NaN" si la dirección no se geocodificó. Se conserva el registro
    # sin punto: la re-geocodificación puede asignárselo a partir de DIRECCION.
    con_punto = isinstance(geom["x"], (int, float)) and isinstance(geom["y"], (int, float))
    return {**attrs, "capa": layer,
            "lon": geom["x"] if con_punto else None,
            "lat": geom["y"] if con_punto else None}
