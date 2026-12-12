"""La versión se ve donde corresponde. La alineación con release-please: tests/test_version_archivos.py."""
import pytest
from django.test import Client

from radar.version import VERSION


def test_es_semantica():
    partes = VERSION.split(".")
    assert len(partes) == 3 and all(p.isdigit() for p in partes)


@pytest.mark.django_db
def test_se_ve_en_como_funciona_y_en_health():
    c = Client()
    assert f"Radar Maipú · v{VERSION}" in c.get("/").content.decode()
    assert c.get("/api/health").json()["version"] == VERSION
