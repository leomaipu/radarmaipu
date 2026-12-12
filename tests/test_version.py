"""La versión vive en un solo número que release-please sube; si se desalinea o no se ve, falla."""
import json
from pathlib import Path

import pytest
from django.test import Client

from radar.version import VERSION

RAIZ = Path(__file__).resolve().parents[1]
# Dentro de la imagen solo está radar/version.py (los archivos de release-please no se copian).
fuera_de_la_imagen = pytest.mark.skipif(not (RAIZ / ".release-please-manifest.json").is_file(),
                                        reason="sin archivos de release-please (dentro de la imagen)")


@fuera_de_la_imagen
def test_coincide_con_el_manifiesto_y_version_txt():
    assert json.loads((RAIZ / ".release-please-manifest.json").read_text(encoding="utf-8"))["."] == VERSION
    assert (RAIZ / "version.txt").read_text(encoding="utf-8").strip() == VERSION


@fuera_de_la_imagen
def test_release_please_sube_radar_version():
    config = json.loads((RAIZ / "release-please-config.json").read_text(encoding="utf-8"))
    assert {"type": "generic", "path": "radar/version.py"} in config["packages"]["."]["extra-files"]
    assert "# x-release-please-version" in (RAIZ / "radar" / "version.py").read_text(encoding="utf-8")


def test_es_semantica():
    partes = VERSION.split(".")
    assert len(partes) == 3 and all(p.isdigit() for p in partes)


@pytest.mark.django_db
def test_se_ve_en_como_funciona_y_en_health():
    c = Client()
    assert f"Radar Maipú · v{VERSION}" in c.get("/").content.decode()
    assert c.get("/api/health").json()["version"] == VERSION
