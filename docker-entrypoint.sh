#!/bin/sh
set -e

# Keep sessions valid across restarts: without a SECRET_KEY from the
# environment, generate one once and keep it on the data volume.
if [ -z "$SECRET_KEY" ]; then
    key_file=/data/secret_key
    if [ ! -s "$key_file" ]; then
        (umask 077 && python -c 'import secrets; print(secrets.token_hex(32))' > "$key_file")
    fi
    SECRET_KEY=$(cat "$key_file")
    export SECRET_KEY
fi

# Any arguments replace the server, e.g. `docker run ... sh`.
if [ "$#" -gt 0 ]; then
    exec "$@"
fi

# Create the database, schema upgrades, settings and the default admin once,
# before the workers start, so they do not race each other on a fresh volume.
python -c 'from app import create_app; create_app()'

exec gunicorn \
    --bind "0.0.0.0:${PORT}" \
    --workers "${WEB_CONCURRENCY}" \
    --threads 4 \
    --timeout 120 \
    --access-logfile - \
    'app:create_app()'
