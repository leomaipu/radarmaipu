# Despliegue en maiproject.cl

Radar Maipú se publica en **https://radar.maiproject.cl** con el script
[`deploy/servidor/14-app-radar.sh`](../deploy/servidor/14-app-radar.sh), con el mismo patrón que
el resto de las apps del servidor (`09-app-soporte`, `10-app-reservas`, `13-app-jpltag`). El script
va en la carpeta `~/maiproject-scripts/` del servidor, junto a `00-config.sh`.

## Arquitectura

```
Internet ─► HAProxy (TLS comodín, HSTS, IPs de admin) ─► 127.0.0.1:8604 ─► maipu-radar (gunicorn, UID 10001)
                                                                             │ red interna del proyecto
                                                                             ├──► maipu-radar-db (PostGIS 17-3.5, UID 999)
                                                                             │    /maipu/data/radar-postgis
                                                                             └──► red maipu-apps ─► gis.maipu.cl (informe en vivo)
```

- **Base PostGIS propia.** El PostgreSQL compartido del servidor (`maipu-postgres`) no trae la extensión
  PostGIS, y modificarlo afectaría a las demás apps. Por eso Radar tiene su propio PostgreSQL 17 + PostGIS
  en una red interna a la que solo llega la app (sin puertos publicados).
- **Contenedores endurecidos.** Solo lectura, sin capacidades, `no-new-privileges`, usuarios sin
  privilegios (10001 la app, 999 la base). `collectstatic` corre al construir la imagen.
- **Salida a Internet.** La app está en `maipu-apps` porque el informe consulta el GIS municipal y el
  geocodificador en vivo. El navegador carga el mapa base de Esri y las imágenes del GIS directamente
  (la CSP lo permite solo para esos orígenes).

## Publicar una versión

Se publica siempre un **tag** (`vX.Y.Z`, ver CONTRIBUTING.md), nunca un commit suelto. El archivo se
sigue llamando con el commit del tag, que es lo que espera `14-app-radar.sh`.

```bash
# En el repositorio. Ej.: VERSION=v1.1.0
git fetch --tags && COMMIT=$(git rev-parse --short "$VERSION^{commit}")
git archive --format=tar.gz --prefix=radarmaipu/ -o radarmaipu-$COMMIT.tar.gz "$VERSION"
scp radarmaipu-<commit>.tar.gz deploy/servidor/14-app-radar.sh maiproject:maiproject-scripts/
# En el servidor (con el buscador semántico activo: ver "Ollama" más abajo)
cd ~/maiproject-scripts && sudo RADAR_OLLAMA=si \
  RADAR_OLLAMA_IMG=ollama/ollama:0.40.17@sha256:ccc42bcd3d5fcf7ab0d532b300382154e1a4da56fc666bdb313b78ebdd912754 \
  bash 14-app-radar.sh radarmaipu-<commit>.tar.gz | tee salida-14-$(date +%F).txt
```

### Ollama: no olvidar las variables

En QA el buscador de giros corre en modo semántico con el contenedor `maipu-radar-ollama`. **Cada publicación debe
llevar `RADAR_OLLAMA=si` y `RADAR_OLLAMA_IMG`** (versión y digest fijos, como arriba). Si se omiten, el script quita
el contenedor de Ollama y `RM_OLLAMA_URL` queda vacío: la app sigue funcionando, pero el buscador cae al modo
léxico sin avisar (pasó el 2026-12-16). Los modelos viven en `/maipu/data/radar-ollama` y no se borran.

- Para cambiar de versión de Ollama, tomar el digest con
  `docker buildx imagetools inspect ollama/ollama:X.Y.Z` y actualizar este ejemplo.
- Opcionales: `RADAR_OLLAMA_MODELO` (por defecto `paraphrase-multilingual`), `RADAR_OLLAMA_CPUS` (1),
  `RADAR_OLLAMA_MEM` y `RADAR_OLLAMA_KEEP_ALIVE` (salen del paquete según `semantico.activo`).
- Comprobar después: `sudo docker ps --filter name=maipu-radar-ollama` y
  `sudo grep RM_OLLAMA_URL /opt/maiproject/apps/radar/secretos/app.env` (debe decir `http://ollama:11434`).

El script se detiene **sin tocar lo publicado** si la versión trae una `SECRET_KEY` escrita, un
`.env`, recursos de CDN en las plantillas, dependencias sin hashes, una imagen que corre como root,
migraciones reescritas o **si falla la suite de pruebas** (corre en la imagen nueva contra un PostGIS
desechable, sin salida a Internet). Antes de migrar respalda la base; si la configuración nueva de
HAProxy no es válida, restaura la anterior.

## Marcha blanca

Por defecto todo el sitio responde solo a las IPs de administración (`/etc/haproxy/ips-admin.lst`).
Abrirlo a Internet es una decisión del municipio:

```bash
sudo RADAR_SOLO_IPS=no RADAR_OLLAMA=si RADAR_OLLAMA_IMG=<la de arriba> bash 14-app-radar.sh radarmaipu-<commit>.tar.gz
```

`/admin/` (checklist de Rentas) y `/api/docs` quedan siempre restringidos a esas IPs.

## Detalles del proxy

- HAProxy termina TLS y pone HSTS; Django no los repite (`DJANGO_DETRAS_DE_PROXY=1` silencia esos dos
  avisos de `check --deploy`, que queda sin observaciones).
- HAProxy fuerza `Permissions-Policy: geolocation=()` en todas las apps. El bloque de Radar lo cambia a
  `geolocation=(self)` solo para `radar.maiproject.cl`, para que funcione "Usar mi ubicación".
- Chequeo de salud: `GET /api/salud` (la app responde y la base acepta consultas).
- Cuerpos de más de 1 MB se cortan con 413 (la app no recibe archivos).

## Tareas programadas (timers de systemd)

| Timer | Cuándo (hora de Chile) | Qué |
| --- | --- | --- |
| `maipu-radar-carga-gis.timer` | Lunes 14:00 | `cargar_gis`: recarga calles, barrios y patentes |
| `maipu-radar-respaldo.timer` | Lunes a viernes 14:00 | `pg_dump` de la base en `/maipu/backups/postgres/radar-AAAA-MM-DD.dump` (14 días) |

Las dos llaman a `/usr/local/sbin/maipu-radar-tarea carga-gis|respaldo`, que espera a que los contenedores estén
arriba antes de empezar. Registro: `journalctl -u maipu-radar-carga-gis` (o `-u maipu-radar-respaldo`).
Próximas ejecuciones: `systemctl list-timers 'maipu-radar-*'`. Para correr una a mano:
`sudo systemctl start maipu-radar-respaldo.service`.

La VM se apaga a las 02:00 UTC (apagado automático de Azure). Los timers usan `Persistent=true`: si la VM estaba
apagada a la hora programada, la tarea corre apenas se enciende (cron la saltaba). La hora se escribe con zona
(`OnCalendar=... 14:00:00 America/Santiago`), así que el cambio de horario de verano no requiere ajustes.
Hasta diciembre de 2026 estas tareas estaban en `/etc/cron.d/maipu-radar`; el script lo borra al instalar.

## Secretos (en `/opt/maiproject/apps/radar/secretos/`, 600)

`django_secret_key`, `db_password` (los genera el script la primera vez), `app.env`, `db.env` y
`credenciales-admin.txt` (usuario administrador de Django; `sudo cat` para verla).

`sentry_dsn` (opcional): DSN del proyecto **radar** en https://errores.maiproject.cl (GlitchTip). El script lo pasa
a la app como `SENTRY_DSN`, con `SENTRY_ENVIRONMENT=maiproject-qa` (otro ambiente: `RADAR_ERRORES_ENTORNO=...`).
Sin el archivo no se envía nada. La verificación final del script muestra el ambiente activo o "sin DSN".
Qué se envía y qué no: ver "Protección de datos personales" en el README.

## Pendientes

- Incluir los respaldos de `/maipu/backups/postgres/radar-*` en el respaldo externo del servidor.
- Abrir a Internet cuando el municipio lo decida (ver "Marcha blanca").

## Versión con tipos de patente, código SII y vocabulario del catastro (diciembre 2026)

Esta versión agrega columnas a las patentes (`cod_sii`, `fecha_inicio`) y la tabla del vocabulario del
catastro. El script aplica las migraciones, pero `cargar_gis --si-vacia` **no recarga** una base que ya tiene
datos: hasta la próxima carga semanal, esas columnas quedan vacías y el buscador no tiene vocabulario. Para
tenerlo de inmediato, después del despliegue:

```bash
sudo docker exec maipu-radar python manage.py cargar_gis   # unos minutos; conserva los puntos re-geocodificados
```

La salida informa `con_cod_sii`, `con_fecha_inicio` y `vocabulario_giros`: si `con_fecha_inicio` es 0, el
formato de `fecha_inic` no es el esperado (avisar antes de activar la antigüedad). Los procesos de la app toman
el vocabulario nuevo solos (revisan cada minuto si hubo una carga), sin reiniciar.

Interruptores en `config/prc/comercio_cercano.json`, ambos en `false` hasta verificar una muestra real:
`sii_verificado` (rubro de cada ícono a partir del código SII) y `antiguedad.fecha_verificada` (tramo de
antigüedad del rubro).
