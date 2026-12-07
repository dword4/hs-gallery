FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/app

COPY requirements.txt .
RUN pip install -r requirements.txt gunicorn==27.0.1

# Run as an unprivileged user that owns the data directory. A named volume
# mounted on /data starts with this ownership.
RUN useradd --system --uid 1000 --home-dir /srv/app gallery \
    && mkdir -p /data \
    && chown gallery:gallery /data

COPY --chown=gallery:gallery config.py run.py docker-entrypoint.sh ./
COPY --chown=gallery:gallery app ./app
RUN chmod +x docker-entrypoint.sh

# Everything the gallery stores lives under /data: the SQLite database,
# uploaded images, thumbnails and the generated session secret. Back up this
# volume to back up the whole site.
ENV DATABASE_URL=sqlite:////data/gallery.db \
    UPLOAD_DIR=/data/uploads \
    THUMB_DIR=/data/thumbs \
    PORT=8000 \
    WEB_CONCURRENCY=2
VOLUME ["/data"]

USER gallery
EXPOSE 8000

ENTRYPOINT ["./docker-entrypoint.sh"]
