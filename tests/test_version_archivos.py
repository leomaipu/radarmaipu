"""Archivos de release-please alineados con radar/version.py. Sin Django: corre en la CI (commits.yml)."""
import json
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
# Dentro de la imagen solo está radar/version.py (los archivos de release-please no se copian).
pytestmark = pytest.mark.skipif(not (RAIZ / ".release-please-manifest.json").is_file(),
                                reason="sin archivos de release-please (dentro de la imagen)")


def _version_py() -> str:
    texto = (RAIZ / "radar" / "version.py").read_text(encoding="utf-8")
    return re.search(r'^VERSION = "([^"]+)"  # x-release-please-version$', texto, flags=re.MULTILINE).group(1)


def test_coincide_con_el_manifiesto_y_version_txt():
    version = _version_py()
    assert json.loads((RAIZ / ".release-please-manifest.json").read_text(encoding="utf-8"))["."] == version
    assert (RAIZ / "version.txt").read_text(encoding="utf-8").strip() == version


def test_release_please_sube_radar_version():
    config = json.loads((RAIZ / "release-please-config.json").read_text(encoding="utf-8"))
    assert {"type": "generic", "path": "radar/version.py"} in config["packages"]["."]["extra-files"]


def test_el_changelog_trae_la_version_actual():
    assert re.search(rf"^## \[?{re.escape(_version_py())}\]?", (RAIZ / "CHANGELOG.md").read_text(encoding="utf-8"),
                     flags=re.MULTILINE)
