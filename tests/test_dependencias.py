"""Piso de seguridad de Django. Evita volver, sin darse cuenta, a una versión con avisos conocidos."""
import django

PISO = (5, 2, 20)  # CVE-2026-132092 (inyección SQL) y otros seis avisos corregidos en 5.2.20


def test_django_no_baja_del_piso_de_seguridad():
    assert django.VERSION[:3] >= PISO, f"Django {django.get_version()} tiene avisos de seguridad conocidos"
