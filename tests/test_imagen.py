"""La imagen copia de forma explícita lo que necesita (Containerfile): nada nuevo puede quedar fuera sin aviso."""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
# Dentro de la imagen no está el Containerfile (ni lo que falte copiar): esta prueba corre sobre el código, en la CI
# de GitHub (.github/workflows/imagen.yml) y en desarrollo.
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


def test_copia_toda_carpeta_de_la_raiz_que_no_este_excluida_a_proposito():
    """Paquetes Python y también carpetas de datos (como config/): una carpeta nueva obliga a decidir."""
    carpetas = {p.name for p in RAIZ.iterdir() if p.is_dir() and not p.name.startswith((".", "__"))}
    faltan = carpetas - FUERA - _copiados()
    assert not faltan, f"Agregar al Containerfile o a FUERA en esta prueba: {sorted(faltan)}"


def test_copia_los_scripts_de_la_raiz_que_usan_las_pruebas():
    scripts = {p.name for p in RAIZ.glob("*.py")} | {"pytest.ini"}
    assert scripts <= _copiados()


def test_lo_copiado_existe():
    for nombre in _copiados() - {"requirements.txt"}:
        assert (RAIZ / nombre).exists(), nombre
