# Setup

## Requirements

- Python 3.9 or newer (the Docker image uses 3.9)
- Redis
- FFmpeg, which includes `ffprobe`

On Ubuntu or Debian:

```bash
sudo apt-get install redis-server ffmpeg
```

## Run

After the [quick start](../README.md#quick-start) install, `./start.sh` starts Redis, migrates the database, syncs with S3 if enabled, starts the Celery worker and serves the app with Gunicorn on port 7860.

To run the parts separately, use three terminals:

```bash
redis-server
```

```bash
celery -A streamforge worker --loglevel=info
```

```bash
python manage.py migrate && python manage.py runserver
```

The app is then on http://127.0.0.1:8000.

### Docker

The `Dockerfile` builds the single-container image used for Hugging Face Spaces (port 7860). `docker-compose.yml` runs Redis, web and worker separately on port 8000:

```bash
docker compose up --build
```

Neither Docker path was tested while writing these docs.

### Admin

```bash
python manage.py createsuperuser
```

Then open `/admin/`.

## Environment variables

All are optional. The app does not read `.env` files by itself. Copy [.env.example](../.env.example), edit it, then load it in your shell:

```bash
cp .env.example .env
set -a; . ./.env; set +a
```

| Variable | Default | Use |
| --- | --- | --- |
| `ALLOWED_HOSTS` | `*` | Comma-separated host names |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Redis address |
| `USE_S3` | `False` | `True` stores files in a bucket |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | none | Bucket credentials |
| `AWS_STORAGE_BUCKET_NAME` | none | Bucket name |
| `AWS_S3_ENDPOINT_URL` | none | For R2, MinIO and other S3-compatible services |
| `AWS_S3_REGION_NAME` | none | Region |
| `AWS_S3_CUSTOM_DOMAIN` | none | Public domain that serves the bucket |
| `AWS_S3_ADDRESSING_STYLE` | `path` | `path` or `virtual` |
| `DJANGO_SUPERUSER_USERNAME`, `_EMAIL`, `_PASSWORD` | none | `start.sh` creates this admin. The password is also the fallback for restored users without a saved hash |
| `WIPE_STORAGE` | none | `True` makes `start.sh` delete **every file in the bucket** and every video row |

The Django secret key is fixed in `streamforge/settings.py`; a `DJANGO_SECRET_KEY` variable is not read.

## S3 mode warnings

- Use a bucket that holds nothing else. The wipe deletes all objects in it.
- Every 10 days the next startup wipes the bucket and video rows. It only checks at startup.
- `hls/<id>/metadata.json` contains the uploader's password hash. Do not use S3 mode with real accounts on a publicly readable bucket.

## Common errors

| What you see | Cause and fix |
| --- | --- |
| Upload returns 500, `No module named 'packaging'` | `pip install packaging` |
| Upload returns 500, connection refused | Redis is not running |
| Video stays `pending` | The Celery worker is not running |
| Status is `failed` | Read the worker log; it prints the FFmpeg error |
| Library shows old videos that do not play | They come from the committed `db.sqlite3`. For an empty database: `rm db.sqlite3 && python manage.py migrate` |
| Pages have no styling or the player does not load | Tailwind, Plyr and hls.js come from public CDNs, so the browser needs internet access |
