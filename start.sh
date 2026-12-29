#!/bin/bash

# Exit immediately if a command exits with a non-zero status
set -e

# All gunicorn workers must share one key, so make it here if none was given.
if [ -z "$DJANGO_SECRET_KEY" ]; then
    export DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')"
fi

echo "==> Starting Redis server..."
redis-server --daemonize yes

echo "==> Running database migrations..."
python manage.py migrate

echo "==> Running S3 database synchronization and cleanup..."
if [ "$WIPE_STORAGE" = "True" ]; then
    python manage.py sync_s3 --wipe
fi
python manage.py sync_s3

echo "==> Creating superuser if env variables exist..."
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
    python manage.py createsuperuser --noinput || echo "Superuser already exists or creation failed."
fi

echo "==> Collecting static files..."
python manage.py collectstatic --noinput

echo "==> Starting Celery worker..."
celery -A streamforge worker --loglevel=info &


echo "==> Starting Gunicorn server on port 7860..."
exec gunicorn streamforge.wsgi:application --bind 0.0.0.0:7860 --workers 3 --timeout 120
