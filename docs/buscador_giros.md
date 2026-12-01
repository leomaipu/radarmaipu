# Buscador de giros en lenguaje natural

El vecino describe su negocio ("vendo completos y churrascos") y Radar le sugiere hasta tres giros para que confirme.
Solo sugiere: el veredicto lo sigue dando el motor de reglas.

## Cómo funciona

| Modo | Cuándo | Qué hace |
|---|---|---|
| Léxico | Siempre (sin servicios externos) | Raíces Snowball en español, sin tildes; puntaje = parte de la consulta, ponderada por IDF, presente en las frases del giro |
| Semántico | Con `RM_OLLAMA_URL` y el índice listo | 0,7 × similitud de embeddings (Ollama, local) + 0,3 × léxico |

- Frases de cada giro: nombre, sinónimos y palabras de actividad de `giros.json`, más `ejemplos` de `buscador_giros.json`.
- El índice semántico se arma en segundo plano al iniciar cada proceso; mientras tanto, y si Ollama falla, responde el modo léxico.
- Privacidad: la consulta viaja por POST (no queda en URLs ni en el log de acceso, que además registra solo la ruta) y no se guarda. Pendiente revisar en el servidor el `log-format` de HAProxy: con `option httplog` registra las URL completas de las demás rutas GET (por ejemplo, la búsqueda de direcciones).

## Medición (prototipo, 23-11-2026)

Set: `tests/datos/frases_giros.json`, 100 frases (50 de desarrollo y 50 de prueba, partidas alternando antes de ajustar).

| Buscador | Conjunto | 1.ª sugerencia correcta | Correcta entre las 3 |
|---|---|---|---|
| Filtro actual por texto exacto | prueba | — | 14,3 % |
| Léxico | desarrollo (usado para ajustar) | 93,8 % | 100 % |
| Léxico | prueba | 53,1 % | 63,3 % |
| Semántico | — | por medir en el servidor | por medir |

Advertencias:

- Las frases las escribió la misma persona que ajustó el buscador. El conjunto "prueba" ya se miró una vez, así que dejó de ser ciego.
- La medición honesta requiere un conjunto **nuevo y ciego** de unas 50 frases escritas por funcionarios de Rentas o tomadas de consultas reales. Se pasa con `--frases`.
- Las frases "sin giro" son pocas (2 en desarrollo y 1 en prueba): la tasa de rechazo no es concluyente.

## Activar Ollama en el servidor (modo sombra primero)

1. Obtener la imagen fijada por versión y digest. La v0.40.17 salió el 10-11-2026; usar una versión estable de al menos 2 semanas:
   ```bash
   sudo docker pull ollama/ollama:0.40.17
   echo "ollama/ollama:0.40.17@$(sudo docker inspect --format '{{index .RepoDigests 0}}' ollama/ollama:0.40.17 | cut -d@ -f2)"
   ```
   La última línea imprime el valor completo para `RADAR_OLLAMA_IMG`.
2. Desplegar con Ollama:
   ```bash
   sudo RADAR_OLLAMA=si RADAR_OLLAMA_IMG='ollama/ollama:0.40.17@sha256:<digest>' bash 14-app-radar.sh <paquete>
   ```
   - Límites: 1 GB de RAM sin swap y 1 CPU (`RADAR_OLLAMA_MEM`, `RADAR_OLLAMA_CPUS`).
   - La primera vez, el script se detiene si la VM tiene menos de RAM disponible que el límite + 512 MB, o menos de 5 GB de disco (se puede forzar con `RADAR_OLLAMA_FORZAR=si`).
   - En modo sombra el modelo sale de la RAM a los 5 minutos sin uso (`RADAR_OLLAMA_KEEP_ALIVE=5m`). Al activar el semántico, redesplegar con `RADAR_OLLAMA_KEEP_ALIVE=-1`.
   - Conviene desplegar fuera de horario: medir y calibrar ocupa 1 CPU durante decenas de segundos.
   - El modelo (`paraphrase-multilingual`, Apache 2.0, ~0,6 GB) se descarga una sola vez.
3. Llega en **modo sombra** (`semantico.activo=false`): los vecinos siguen con el modo léxico. El script imprime la medición y la tabla de calibración, que usan Ollama.
4. Con la tabla, fijar `peso_semantico`, `peso_lexico` (= 1 − peso) y `umbral_minimo`. Pasar `activo` a `true` solo si el semántico supera al léxico. Va en un PR, como siempre.
5. Vigilar memoria y CPU unos días: `sudo docker stats maipu-radar-ollama`. Ojo: el healthcheck (`ollama show`) solo confirma que el modelo está en disco. Si el modelo no cabe en el límite, el sistema mata al proceso que lo carga, el contenedor sigue "healthy" y la app sigue en modo léxico. Por eso hay que mirar `docker stats` y `docker logs maipu-radar-ollama` después de la calibración.
   - Para desactivar: redesplegar sin `RADAR_OLLAMA=si` (el contenedor se elimina; la app sigue en modo léxico).
   - Para recuperar el disco: `sudo docker rmi ollama/ollama:0.40.17` y `sudo rm -rf /maipu/data/radar-ollama`.
6. Comparar otros modelos sin tocar producción: `python manage.py evaluar_buscador --modelo bge-m3` (con el modelo ya descargado).
