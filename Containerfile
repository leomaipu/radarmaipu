# Imagen de la aplicación: Python + bibliotecas geoespaciales que necesita GeoDjango (GDAL, GEOS, PROJ).
# Corre como usuario sin privilegios (10001) y funciona con el sistema de archivos de solo lectura.
FROM docker.io/library/python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends binutils gdal-bin libproj-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --require-hashes -r requirements.txt

# Solo lo que la app y sus pruebas necesitan (las pruebas corren dentro de la imagen antes de publicar, ver
# deploy/servidor). Copia explícita: nada inesperado del directorio entra a la imagen. Al agregar un paquete
# Python o un archivo que se lea en ejecución, sumarlo aquí (lo vigila tests/test_imagen.py).
COPY manage.py pytest.ini medir.py diagnostico_calles.py ./
COPY api/ api/
COPY config/ config/
COPY nucleo/ nucleo/
COPY radar/ radar/
COPY territorio/ territorio/
COPY tramites/ tramites/
COPY web/ web/
COPY tests/ tests/
RUN DJANGO_SECRET_KEY=build python manage.py collectstatic --noinput \
 && groupadd -g 10001 app && useradd -u 10001 -g app -M -s /usr/sbin/nologin app

USER 10001
EXPOSE 8000
CMD ["gunicorn", "radar.wsgi:application", "-c", "radar/gunicorn.conf.py"]
