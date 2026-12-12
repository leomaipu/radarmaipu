"""Instalar la web progresiva en el navegador (Playwright): iPhone/iPad con guía, Android con el diálogo del sistema.

Mismos requisitos que test_flujo.py (app corriendo y Playwright fuera del contenedor):
    RM_E2E_URL=http://127.0.0.1:8000 .venv-e2e/bin/python -m pytest tests_e2e -p no:django
"""
import os
import re

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
BASE = os.environ.get("RM_E2E_URL", "http://127.0.0.1:8000").rstrip("/") + "/"
ZH5_TALLER = "?lat=-33.5&lon=-70.77&giro=taller_mecanico"
UA_IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
             "Version/18.0 Mobile/15E148 Safari/604.1")
UA_ANDROID = ("Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/140.0.0.0 Mobile Safari/537.36")
# Simula el aviso de Chrome: Playwright no puede producir el beforeinstallprompt real.
AVISO_FALSO = """
  window.__pedido = 0;
  window.__simularAviso = (respuesta) => {
    const e = new Event("beforeinstallprompt", { cancelable: true });
    e.prompt = () => { window.__pedido += 1; return Promise.resolve(); };
    e.userChoice = Promise.resolve({ outcome: respuesta });
    dispatchEvent(e);
  };
"""


@pytest.fixture(scope="module")
def navegador():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch(channel=os.environ.get("RM_E2E_CANAL", "chrome") or None)
        yield b
        b.close()


def _pagina(navegador, ua, script=None):
    ctx = navegador.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                locale="es-CL", user_agent=ua)
    pg = ctx.new_page()
    if os.environ.get("RM_E2E_SIN_RED"):
        pg.route(re.compile(r"^https?://(?!127\.0\.0\.1|localhost)"), lambda r: r.fulfill(status=204, body=""))
    if script:
        pg.add_init_script(script)
    pg.errores = []
    pg.on("console", lambda m: m.type == "error" and pg.errores.append(m.text))
    pg.on("pageerror", lambda e: pg.errores.append(str(e)))
    return ctx, pg


@pytest.fixture
def iphone(navegador):
    ctx, pg = _pagina(navegador, UA_IPHONE)
    yield pg
    ctx.close()


@pytest.fixture
def android(navegador):
    ctx, pg = _pagina(navegador, UA_ANDROID, AVISO_FALSO)
    yield pg
    ctx.close()


def esperar_informe(pg):
    pg.wait_for_selector("#informe", timeout=30000)
    pg.wait_for_timeout(400)


def test_iphone_el_boton_abre_la_guia_y_cierra_el_dialogo_anterior(iphone):
    iphone.goto(BASE)
    iphone.click("[data-abrir='acerca']")
    boton = iphone.locator("#btn-instalar")
    assert boton.is_visible()
    boton.click()
    assert iphone.locator("#instalar-guia").is_visible()
    assert not iphone.locator("#acerca").is_visible()
    assert "Agregar a inicio" in iphone.inner_text("#instalar-guia")
    iphone.click("#instalar-guia >> text=Entendido")
    assert not iphone.locator("#instalar-guia").is_visible()
    assert iphone.errores == []


def test_iphone_invita_despues_del_primer_resultado_y_ahora_no_la_silencia(iphone):
    iphone.goto(BASE)
    assert not iphone.locator("#invitar-instalar").is_visible(), "no debe aparecer antes de ver un resultado"
    iphone.goto(BASE + ZH5_TALLER)
    esperar_informe(iphone)
    invitacion = iphone.locator("#invitar-instalar")
    invitacion.wait_for(state="visible", timeout=5000)
    iphone.click("[data-instalar-descartar]")
    assert not invitacion.is_visible()
    iphone.reload()
    esperar_informe(iphone)
    iphone.wait_for_timeout(500)
    assert not invitacion.is_visible(), "después de «Ahora no» se respeta el silencio"
    assert iphone.errores == []


def test_iphone_instalar_desde_la_invitacion_abre_la_guia(iphone):
    iphone.goto(BASE + ZH5_TALLER)
    esperar_informe(iphone)
    iphone.locator("#invitar-instalar").wait_for(state="visible", timeout=5000)
    iphone.click("#invitar-instalar [data-instalar]")
    assert iphone.locator("#instalar-guia").is_visible()
    assert not iphone.locator("#invitar-instalar").is_visible()


def test_ya_instalada_no_ofrece_nada(navegador):
    ctx, pg = _pagina(navegador, UA_IPHONE, "Object.defineProperty(navigator, 'standalone', { get: () => true });")
    try:
        pg.goto(BASE + ZH5_TALLER)
        esperar_informe(pg)
        pg.wait_for_timeout(500)
        assert not pg.locator("#invitar-instalar").is_visible()
        pg.click("[data-abrir='acerca']")
        assert not pg.locator("#btn-instalar").is_visible()
        assert pg.errores == []
    finally:
        ctx.close()


def test_android_sin_aviso_del_navegador_no_muestra_el_boton(android):
    android.goto(BASE)
    android.click("[data-abrir='acerca']")
    assert not android.locator("#btn-instalar").is_visible()


def test_android_con_aviso_el_boton_abre_el_dialogo_del_sistema(android):
    android.goto(BASE)
    android.evaluate("window.__simularAviso('accepted')")
    android.click("[data-abrir='acerca']")
    boton = android.locator("#btn-instalar")
    assert boton.is_visible()
    boton.click()
    android.wait_for_function("window.__pedido === 1")
    android.wait_for_timeout(200)
    assert not boton.is_visible(), "el aviso se usa una sola vez"
    assert android.errores == []


def test_android_rechazar_el_dialogo_silencia_la_invitacion(android):
    android.goto(BASE + ZH5_TALLER)
    android.evaluate("window.__simularAviso('dismissed')")
    esperar_informe(android)
    android.locator("#invitar-instalar").wait_for(state="visible", timeout=5000)
    android.click("#invitar-instalar [data-instalar]")
    android.wait_for_function("window.__pedido === 1")
    clave = android.evaluate("JSON.parse(document.getElementById('config-instalar').textContent).clave_descarte")
    assert android.evaluate(f"Number(localStorage.getItem({clave!r})) > 0")


def test_escritorio_no_invita(navegador):
    ctx = navegador.new_context(viewport={"width": 1440, "height": 900}, locale="es-CL")
    pg = ctx.new_page()
    pg.add_init_script(AVISO_FALSO)
    try:
        pg.goto(BASE + ZH5_TALLER)
        pg.evaluate("window.__simularAviso('accepted')")
        esperar_informe(pg)
        pg.wait_for_timeout(500)
        assert not pg.locator("#invitar-instalar").is_visible(), "con mouse no se interrumpe con la invitación"
    finally:
        ctx.close()
