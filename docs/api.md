# API de Radar Maipú

Base: `https://radar.maiproject.cl/api/`. Hecha con Django Ninja (`api/views.py`); responde JSON.

- **Acceso.** Mientras dure la marcha blanca (`RADAR_SOLO_IPS=si`), HAProxy solo deja pasar las IP de `/etc/haproxy/ips-admin.lst`; desde otras IP responde 403.
- **Sin autenticación.** La API es de solo lectura.
- **Coordenadas.** WGS 84 (EPSG:4326), en grados decimales: `lon` ≈ −70,7 y `lat` ≈ −33,5 en Maipú.
- **Errores.** 422 si un parámetro no es válido (Ninja explica el problema en `detail`), 400 si el rectángulo de `/patentes` no es válido y 502 si el geocodificador externo no responde.

## Rutas

| Método y ruta | Para qué | Parámetros |
|---|---|---|
| `GET /health` | Estado de la carga del GIS, conteos y configuración del PRC | — |
| `GET /salud` | Chequeo liviano de HAProxy (no figura en el esquema) | — |
| `GET /giros` | Lista de giros que entiende el motor: `codigo`, `nombre`, `clase_ordenanza`, `requiere_ordenanza_alcoholes` | — |
| `POST /giros/sugerir` | Sugiere hasta 3 giros para una descripción libre | Cuerpo JSON `{"q": "vendo completos"}` (máx. 200 caracteres) |
| `GET /informe` | **Informe orientativo de factibilidad** de un giro en un punto | `lat`, `lon`, `giro` (código de `/giros`); opcionales `escala`, `frente_via`, `formato`, `regimen` |
| `GET /punto` | Calle más cercana y patentes en un radio | `lon`, `lat`; `radio_m` (por defecto 150; máx. 1000) |
| `GET /patentes` | Patentes dentro de un rectángulo (máx. 500) | `minlon`, `minlat`, `maxlon`, `maxlat` |
| `GET /calles` | Busca calles por nombre (máx. 20) | `q` (2 a 60 caracteres) |
| `GET /barrios` | Lista de barrios o búsqueda por nombre (máx. 21) | `q` opcional (2 a 60 caracteres) |
| `GET /buscar-direccion` | Geocodifica un texto a candidatos con coordenadas | `q` (3 a 150 caracteres) |
| `GET /direccion` | Dirección de un punto (geocodificación inversa) | `lon`, `lat` |

## `/informe` en detalle

Parámetros opcionales:

| Parámetro | Valores | Para qué |
|---|---|---|
| `escala` | `basico`, `menor`, `mediano`, `mayor` | Escala del equipamiento, cuando la zona la exige |
| `frente_via` | código de la vía (letras, números, `.`, `_`, `-`) | Frente declarado por el vecino. Sin él, la vía es solo un frente *probable*: nunca habilita por sí sola |
| `formato` | `json` (por defecto) o `texto` | `texto`: versión resumida en texto plano |
| `regimen` | `mef` o `comercial` | Solo para `formato=texto`: qué checklist de Rentas incluir |

Respuesta JSON, campos principales:

- `resultado.estado`: `PERMITIDO`, `PERMITIDO_CON_CONDICION`, `NO_PERMITIDO` o `NO_CONCLUYENTE`, con `motivo` y `articulo`.
- `zona`: la zona del PRC en el punto.
- `giro`: el giro consultado.
- `advertencias`: lista de `{tipo, texto}`.
- `edificacion`, `vialidad` y `riesgos`: resultado de cada capa.
- `secciones`: estado de cada capa del GIS.
- `checklist_rentas`: documentos para Rentas, por régimen.
- `comercio_cercano`: resumen en 300 m, con conteos por categoría, ejemplos similares y antigüedad y códigos SII **solo agregados**.
- `fuentes`, `aviso`, `version_informe` y `fecha_generacion`.

El informe es orientativo: no reemplaza el Certificado de Informaciones Previas (CIP).

## Ejemplos

```bash
# Desde una IP autorizada
curl -s 'https://radar.maiproject.cl/api/giros' | head -c 400
curl -s 'https://radar.maiproject.cl/api/informe?lat=-33.48&lon=-70.76&giro=bazar' | python3 -m json.tool | head -40
curl -s 'https://radar.maiproject.cl/api/informe?lat=-33.48&lon=-70.76&giro=bazar&formato=texto&regimen=mef'
curl -s -X POST 'https://radar.maiproject.cl/api/giros/sugerir' -H 'Content-Type: application/json' -d '{"q":"vendo completos"}'
curl -s 'https://radar.maiproject.cl/api/punto?lon=-70.76&lat=-33.48&radio_m=200'

# Desde el propio servidor (HAProxy lo rechaza con 403): dentro del contenedor, contra la app
sudo docker exec maipu-radar python -c "
import http.client; c = http.client.HTTPConnection('127.0.0.1', 8000, timeout=15)
c.request('GET', '/api/informe?lat=-33.48&lon=-70.76&giro=bazar&formato=texto', headers={'Host': 'localhost'})
print(c.getresponse().read().decode())"
```

## Documentación interactiva (Swagger) y esquema OpenAPI

- **Esquema completo, sin cambiar nada en el servidor.** Sale de la app desplegada y es siempre la versión al día:
  ```bash
  sudo docker exec maipu-radar python manage.py shell -v 0 -c "import json; from api.views import api; print(json.dumps(api.get_openapi_schema(), ensure_ascii=False, indent=1))" > radar-openapi.json
  ```
  Se puede abrir en <https://editor.swagger.io> (Archivo → Importar archivo).
- **Swagger en el sitio (`/api/docs`).** En producción está apagado y responde 404. Se enciende con `RM_API_DOCS_PUBLICA=1` en el entorno de la app; hoy el script de despliegue no la expone. Aun encendida, HAProxy deja `/api/docs` y `/api/openapi.json` solo para las IP autorizadas.
- **En desarrollo** (`DEBUG=True`): `http://localhost:8000/api/docs`.

## Privacidad

- `/giros/sugerir` va por POST para que el texto no quede en URL ni registros; Radar no lo guarda.
- `/patentes` y `/punto` entregan por patente la dirección, actividad, tipo, año y semestre, pero nunca el código SII ni la fecha de inicio: esos solo aparecen agregados por comuna en `/informe`.

## Pantallas del sitio (no son API)

`/panel/...` devuelve fragmentos HTML para la propia página (HTMX). Cambian con el diseño, así que no conviene integrarse con ellos: para otros sistemas, usar `/api/`.
