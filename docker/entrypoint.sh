#!/bin/sh
# Prepare the database, then hand over to the CMD (daphne by default).
# Set SKIP_MIGRATE=1 to skip migrations (e.g. when running one-off commands).
set -eu

python manage.py wait_for_db

if [ "${SKIP_MIGRATE:-0}" != "1" ]; then
    python manage.py migrate --noinput
fi

exec "$@"
