from django.apps import AppConfig
from django.core import checks


class WebConfig(AppConfig):
    name = "web"
    verbose_name = "Sitio del vecino"

    def ready(self):
        checks.register(revisar_config_pwa)


def revisar_config_pwa(app_configs=None, **kwargs):
    """config/pwa.json inválido se detecta en `manage.py check` (y al migrar o levantar runserver), no en el teléfono."""
    from . import pwa
    try:
        pwa.cargar()
    except (OSError, ValueError) as error:  # ValueError incluye JSON mal formado y ConfiguracionPWAInvalida
        return [checks.Error(str(error), id="web.E001")]
    return []
