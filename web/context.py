from django.conf import settings

from . import pwa as pwa_mod


def ajustes_publicos(request):
    return {"RADAR": settings.RADAR}


def pwa(request):
    """Identidad de la app instalada (config/pwa.json) para las etiquetas del <head> y la invitación a instalar."""
    cfg = pwa_mod.cargar()
    return {"PWA": cfg, "PWA_NAVEGADOR": pwa_mod.para_el_navegador(cfg)}
