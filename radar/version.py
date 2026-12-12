"""
Versión de Radar Maipú, con versionado semántico (MAYOR.MENOR.PARCHE). Se muestra en «Cómo funciona»
y en GET /api/health, para saber qué versión está publicada.

No se edita a mano: la sube release-please (.github/workflows/version.yml) según los mensajes de
commit que entran a Dev (feat: sube MENOR, fix: sube PARCHE). Ver CONTRIBUTING.md.
"""

VERSION = "1.1.0"  # x-release-please-version
