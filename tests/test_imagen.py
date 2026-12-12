"""La imagen copia de forma explícita lo que necesita (Containerfile): nada nuevo puede quedar fuera sin aviso."""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
# Dentro de la imagen (donde corre la puerta de calidad del despliegue) no está el Containerfile: nada que revisar.
pytestmark = pytest.mark.skipif(not (RAIZ / "Containerfile").is_file(), reason="sin Containerfile (dentro de la imagen)")
# Carpetas de la raíz que no van en la imagen: entornos, despliegue, documentación y pruebas de navegador.
FUERA = {"deploy", "docs", "propuestas-ux", "scripts", "tests_e2e", "staticfiles"}


def _copiados() -> set[str]:
    texto = (RAIZ / "Containerfile").read_text(encoding="utf-8")
    nombres = set()
    for linea in re.findall(r"^COPY\s+(.+)$", texto, flags=re.MULTILINE):
        *origenes, _destino = linea.split()
        nombres.update(o.rstrip("/") for o in origenes if not o.startswith("--"))
    return nombres


def test_no_copia_el_directorio_completo():
    assert "." not in _copiados()


def test_copia_todos_los_paquetes_python_y_la_configuracion():
    paquetes = {p.parent.name for p in RAIZ.glob("*/__init__.py")}
    paquetes |= {"config", "tests", "web"}
    assert paquetes - FUERA <= _copiados()


def test_copia_los_scripts_de_la_raiz_que_usan_las_pruebas():
    scripts = {p.name for p in RAIZ.glob("*.py")} | {"pytest.ini"}
    assert scripts <= _copiados()


def test_lo_copiado_existe():
    for nombre in _copiados() - {"requirements.txt"}:
        assert (RAIZ / nombre).exists(), nombre
