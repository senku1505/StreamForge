#!/usr/bin/env bash
# Run everything on your computer: stand-in storage, website and worker.
# Needs FFmpeg, and: pip install -r requirements-dev.txt
# Every start is a fresh one, because the stand-in storage keeps files in memory.
set -euo pipefail
cd "$(dirname "$0")/.."

export DJANGO_DEBUG=1 DJANGO_SECRET_KEY=local-only
export S3_ENDPOINT_URL=http://127.0.0.1:5055 S3_REGION=us-east-1 S3_BUCKET=streamforge
export S3_ACCESS_KEY_ID=local S3_SECRET_ACCESS_KEY=local
export WORKER_URL=http://127.0.0.1:7860 WORKER_SECRET=local-only
unset DATABASE_URL

trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
python -m moto.server -p 5055 >/dev/null 2>&1 &
for _ in $(seq 50); do curl -s "$S3_ENDPOINT_URL" >/dev/null && break; sleep 0.2; done
rm -f local.sqlite3
python manage.py migrate -v 0
python manage.py setup_storage http://127.0.0.1:8000 http://localhost:8000 >/dev/null
python manage.py worker &
python manage.py runserver 127.0.0.1:8000
