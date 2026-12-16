"""Web progresiva (PWA): lee config/pwa.json y arma lo que necesitan el manifiesto y las plantillas.

Toda la identidad de la app instalada (nombre, colores, íconos, comportamiento de la invitación a
instalar) vive en ese archivo. Este módulo solo la valida y la traduce: al manifiesto web (Android y
computador) y a las etiquetas que lee el iPhone, que no usa el manifiesto para el ícono ni el título.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

RUTA_DEFAULT = Path(__file__).resolve().parent.parent / "config" / "pwa.json"

MODOS = {"standalone", "fullscreen", "minimal-ui", "browser"}
PROPOSITOS = {"any", "maskable", "monochrome"}
BARRAS_IOS = {"default", "black", "black-translucent"}
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_TAMANO = re.compile(r"^\d{2,4}x\d{2,4}$")


class ConfiguracionPWAInvalida(ValueError):
    """config/pwa.json no tiene la forma esperada: lo avisa `manage.py check` (web.E001), no el teléfono del vecino."""


def _exigir(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise ConfiguracionPWAInvalida(f"config/pwa.json: {mensaje}")


def validar(cfg: dict) -> dict:
    for campo in ("nombre", "nombre_corto", "descripcion", "idioma", "url_inicio", "alcance"):
        _exigir(isinstance(cfg.get(campo), str) and cfg[campo].strip() != "", f"falta «{campo}»")
    for campo in ("url_inicio", "alcance"):
        _exigir(cfg[campo].startswith("/") and not cfg[campo].startswith("//"), f"«{campo}» debe ser una ruta del sitio")
    _exigir(cfg.get("modo") in MODOS, f"«modo» debe ser uno de {sorted(MODOS)}")
    for campo in ("color_fondo", "color_tema"):
        _exigir(bool(_COLOR.match(str(cfg.get(campo, "")))), f"«{campo}» debe ser un color #rrggbb")
    iconos = cfg.get("iconos")
    _exigir(isinstance(iconos, list) and len(iconos) > 0, "faltan «iconos»")
    for i in iconos:
        _exigir(isinstance(i, dict), "cada ícono debe ser un objeto con «archivo» y «tamano»")
        _exigir(isinstance(i.get("archivo"), str) and bool(_TAMANO.match(str(i.get("tamano", "")))),
                "cada ícono necesita «archivo» y «tamano» (ej. 192x192)")
        _exigir(i.get("proposito", "any") in PROPOSITOS, f"«proposito» debe ser uno de {sorted(PROPOSITOS)}")
    apple = cfg.get("icono_apple")
    _exigir(isinstance(apple, dict), "falta «icono_apple» con «archivo» y «tamano»")
    _exigir(isinstance(apple.get("archivo"), str) and bool(_TAMANO.match(str(apple.get("tamano", "")))),
            "falta «icono_apple» con «archivo» y «tamano»")
    _exigir(cfg.get("barra_estado_ios", "default") in BARRAS_IOS, f"«barra_estado_ios» debe ser uno de {sorted(BARRAS_IOS)}")
    invitacion = cfg.get("invitacion")
    _exigir(isinstance(invitacion, dict), "falta «invitacion»")
    _exigir(isinstance(invitacion.get("clave_descarte"), str) and invitacion["clave_descarte"] != "",
            "falta «invitacion.clave_descarte»")
    dias = invitacion.get("dias_de_silencio")
    _exigir(isinstance(dias, int) and not isinstance(dias, bool) and dias >= 0,
            "«invitacion.dias_de_silencio» debe ser un entero >= 0")
    return cfg


@lru_cache(maxsize=4)
def cargar(ruta: Path = RUTA_DEFAULT) -> dict:
    with open(ruta, encoding="utf-8") as f:
        return validar(json.load(f))


def manifiesto(cfg: dict, url_estatico: Callable[[str], str]) -> dict:
    """Manifiesto web (W3C) a partir de la configuración. url_estatico resuelve la ruta con hash del archivo."""
    return {
        "name": cfg["nombre"],
        "short_name": cfg["nombre_corto"],
        "description": cfg["descripcion"],
        "lang": cfg["idioma"],
        "start_url": cfg["url_inicio"],
        "scope": cfg["alcance"],
        "display": cfg["modo"],
        "background_color": cfg["color_fondo"],
        "theme_color": cfg["color_tema"],
        "categories": list(cfg.get("categorias", [])),
        "icons": [{"src": url_estatico(i["archivo"]), "sizes": i["tamano"], "type": "image/png",
                   "purpose": i.get("proposito", "any")} for i in cfg["iconos"]],
    }


def para_el_navegador(cfg: dict) -> dict:
    """Lo que necesita web/js/instalar.js (va con json_script, nunca como JavaScript en línea)."""
    inv = cfg["invitacion"]
    return {"clave_descarte": inv["clave_descarte"], "dias_de_silencio": inv["dias_de_silencio"]}
