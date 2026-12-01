from nucleo.privacy import PATENTE_PUBLIC_FIELDS, PERSONAL_FIELDS, filter_attributes


RAW = {
    "estado_pat": "VIGENTE", "tipo_paten": "COMERCIAL", "Año": "2026",
    "rut_negoci": "12.345.678-9", "razon_soci": "JUAN PEREZ", "nombre_rep": "JUAN PEREZ",
    "rut_rep_le": "9.999.999-9", "direc_rep_": "Calle Falsa 123", "DIRECCION": "Av. X 456",
    "direc_nego": "Av. X 456", "Match_addr": "Av. X 456", "total_paga": 150000, "rol": "123",
}


def test_personal_fields_never_pass():
    out = filter_attributes(RAW, PATENTE_PUBLIC_FIELDS)
    assert set(out) <= set(PATENTE_PUBLIC_FIELDS)
    assert not (set(out) & PERSONAL_FIELDS)
    assert "rut_negoci" not in out and "razon_soci" not in out


def test_public_fields_are_kept():
    out = filter_attributes(RAW, PATENTE_PUBLIC_FIELDS)
    assert out == {"DIRECCION": "Av. X 456", "estado_pat": "VIGENTE", "tipo_paten": "COMERCIAL", "Año": "2026"}


def test_direccion_is_public_but_representative_data_is_not():
    assert "DIRECCION" in PATENTE_PUBLIC_FIELDS
    assert "direc_rep_" in PERSONAL_FIELDS and "rut_rep_le" in PERSONAL_FIELDS
    assert "direc_nego" in PERSONAL_FIELDS  # pendiente de confirmación jurídica


def test_whitelist_does_not_overlap_personal_fields():
    assert not (set(PATENTE_PUBLIC_FIELDS) & PERSONAL_FIELDS)


def test_cod_sii_y_fecha_inicio_se_cargan_pero_no_salen_por_patente():
    """Aprobados (2026-12-01) para uso agregado: entran a la base, pero a_dict (API pública) no los entrega."""
    from territorio.models import Patente
    assert "cod_sii" in PATENTE_PUBLIC_FIELDS and "fecha_inic" in PATENTE_PUBLIC_FIELDS
    d = Patente(capa="Comerciales", cod_sii="561000", direccion="X").a_dict()
    assert "cod_sii" not in d and "fecha_inicio" not in d and "fecha_inic" not in d


def test_montos_y_rol_quedan_fuera():
    for campo in ("total_paga", "total_emis", "fecha_pago", "fecha_emis", "rol", "rol_neg", "clave"):
        assert campo not in PATENTE_PUBLIC_FIELDS
