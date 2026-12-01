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
| Semántico (Ollama, 0,7/0,45) | prueba | 75,5 % | 85,7 % |

Advertencias:

- Las frases las escribió la misma persona que ajustó el buscador. El conjunto "prueba" ya se miró una vez, así que dejó de ser ciego.
- La medición honesta requiere un conjunto **nuevo y ciego** de unas 50 frases escritas por funcionarios de Rentas o tomadas de consultas reales. Se pasa con `--frases`.
- Las frases "sin giro" son pocas (2 en desarrollo y 1 en prueba): la tasa de rechazo no es concluyente.

### Calibración (2026-12-01, vm01)

Medido con `paraphrase-multilingual` en Ollama 0.40.17, con 1 CPU. Latencia por consulta: p50 ~100 ms y p95 ~140 ms.

| Peso semántico / umbral | Desarrollo top1 / top3 (49 frases, con las copiadas como ejemplos) | Prueba top1 / top3 | Frases sin giro rechazadas (desarrollo / prueba) |
|---|---|---|---|
| 0,5 / 0,40 | 93,9 / 100 | 69,4 / 75,5 | 2 de 2 / 1 de 1 |
| 0,6 / 0,40 | 93,9 / 100 | 69,4 / 85,7 | 2 de 2 / 1 de 1 |
| 0,6 / 0,45 | 93,9 / 100 | 67,3 / 77,6 | 2 de 2 / 1 de 1 |
| **0,7 / 0,45** (vigente) | 89,8 / 100 | **75,5 / 85,7** | 1 de 2 / 1 de 1 |
| 0,7 / 0,50 | 89,8 / 98,0 | 73,5 / 81,6 | 2 de 2 / 1 de 1 |
| Léxico | 93,8 / 100 | 53,1 / 63,3 | — |

- Se mantienen los valores del prototipo (0,7 / 0,3 / 0,45). Se fijaron antes de mirar el conjunto "prueba", así que su resultado ahí es el menos sesgado de la tabla.
- Los valores más bajos ganan en desarrollo (el conjunto usado para ajustar) y pierden en prueba. Es compatible con sobreajuste, aunque las diferencias son de 2 a 4 frases de 49.
- Costo: con 0,7 / 0,45, una de las dos frases de desarrollo sin giro en Radar ("lentes ópticos", "tatuajes") recibe una sugerencia; la medición no registró cuál. El vecino igual confirma el giro.
- Una paráfrasis sin palabras en común con el giro aparece desde coseno 0,45 / 0,7 ≈ 0,64.
- Después de esta comparación el conjunto "prueba" ya no es ciego. La medición definitiva sigue pendiente: hace falta un conjunto escrito por Rentas.

### Memoria

- Con el modelo cargado, Ollama usó 903 MiB de un límite de 1 GiB (88 %): quedan ~120 MiB de margen.
- La VM tiene 3,8 GiB de RAM; durante la medición había 1,5 GiB disponibles y 1 GiB de swap en uso.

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
   - En modo sombra el modelo sale de la RAM a los 5 minutos sin uso (`RADAR_OLLAMA_KEEP_ALIVE=5m`). Con `semantico.activo=true` el script usa `-1` por defecto (ver "Activar para los vecinos").
   - Conviene desplegar fuera de horario: medir y calibrar ocupa 1 CPU durante decenas de segundos.
   - El modelo (`paraphrase-multilingual`, Apache 2.0, ~0,6 GB) se descarga una sola vez.
3. Llega en **modo sombra** (`semantico.activo=false`): los vecinos siguen con el modo léxico. El script imprime la medición y la tabla de calibración, que usan Ollama.
4. Con la tabla, fijar `peso_semantico`, `peso_lexico` (= 1 − peso) y `umbral_minimo`. Pasar `activo` a `true` solo si el semántico supera al léxico. Va en un PR, como siempre.
5. Vigilar memoria y CPU unos días: `sudo docker stats maipu-radar-ollama`. Ojo: el healthcheck (`ollama show`) solo confirma que el modelo está en disco. Si el modelo no cabe en el límite, el sistema mata al proceso que lo carga, el contenedor sigue "healthy" y la app sigue en modo léxico. Por eso hay que mirar `docker stats` y `docker logs maipu-radar-ollama` después de la calibración.
   - Para desactivar: redesplegar sin `RADAR_OLLAMA=si` (el contenedor se elimina; la app sigue en modo léxico).
   - Para recuperar el disco: `sudo docker rmi ollama/ollama:0.40.17` y `sudo rm -rf /maipu/data/radar-ollama`.
6. Comparar otros modelos sin tocar producción: `python manage.py evaluar_buscador --modelo bge-m3` (con el modelo ya descargado).

## Activar para los vecinos (`semantico.activo=true`)

Con el modelo fuera de la RAM, la primera búsqueda tarda en cargarlo y, mientras tanto, responde el modo léxico. Por eso, al activar, el modelo queda siempre cargado y con más margen de memoria.

1. Antes de desplegar, revisar:
   ```bash
   free -h          # con Ollama cargado (~0,9 GiB): "available" >= (RADAR_OLLAMA_MEM − 0,9 GiB) + 512 MB; con 1280m, ~0,9 GiB
   df -h /          # al menos 2 GB libres
   ```
2. Desplegar. Con `semantico.activo=true` en el paquete, el script usa por defecto `RADAR_OLLAMA_KEEP_ALIVE=-1` (modelo siempre cargado) y `RADAR_OLLAMA_MEM=1280m`:
   ```bash
   sudo RADAR_OLLAMA=si RADAR_OLLAMA_IMG='<la misma imagen fijada>' bash 14-app-radar.sh <paquete>
   ```
   `RADAR_OLLAMA_MEM` es un tope, no una reserva: Ollama sigue usando ~0,9 GiB. Se puede subir a 1536m si `free` lo permite. Si se fija otro `RADAR_OLLAMA_KEEP_ALIVE`, el script avisa.
3. Después de desplegar:
   ```bash
   sudo docker stats --no-stream maipu-radar-ollama        # uso bajo el tope, idealmente < 85 %
   sudo docker logs --since 15m maipu-radar-ollama 2>&1 | grep -iE "oom|killed|out of memory"   # no debe imprimir nada
   sudo docker inspect --format '{{.State.OOMKilled}}' maipu-radar-ollama                        # false
   sudo dmesg -T | grep -i "killed process" | tail -3   # el kernel mata al proceso que carga el modelo sin reiniciar el contenedor
   ```
4. Probar una búsqueda en frío, apenas termina el despliegue. Va dentro del contenedor, contra la app, porque HAProxy rechaza (403) las consultas que no vienen de IP autorizadas, incluido el propio servidor:
   ```bash
   sudo docker exec maipu-radar python -c "
   import http.client, json, time
   c = http.client.HTTPConnection('127.0.0.1', 8000, timeout=10); t = time.time()
   c.request('POST', '/api/giros/sugerir', json.dumps({'q': 'bencinera'}), {'Host': 'localhost', 'Content-Type': 'application/json'})
   resp = c.getresponse(); cuerpo = resp.read(); print('HTTP', resp.status, round(time.time() - t, 2), 's')
   r = json.loads(cuerpo) if resp.status == 200 else {}; print(r.get('modo'), [s['codigo'] for s in r.get('sugerencias', [])])"
   ```
   Los primeros segundos puede responder `lexico` mientras cada proceso arma su índice. Al minuto debe responder `semantico` en menos de 1 s (repetirlo un par de veces: cada proceso de la app arma su propio índice). Repetirlo al día siguiente, sin haber usado el sitio: con `KEEP_ALIVE=-1` debe seguir en `semantico` y sin demora.
5. Vigilar unos días `docker stats`, el swap de la VM (`free -h`) y la paginación (`vmstat 5 5`: columnas `si`/`so` cercanas a 0). Con el modelo siempre cargado, las demás apps tienen ~0,9 GiB menos. Si Ollama se acerca al tope o la VM empieza a usar más swap, volver a modo sombra: PR con `activo=false` o redesplegar sin `RADAR_OLLAMA=si`.
