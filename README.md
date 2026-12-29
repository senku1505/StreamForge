# StreamForge

StreamForge turns uploaded videos into 1080p and 720p HLS streams you can watch in the browser.

[Live demo](https://senku1505-streamforge.hf.space/)

![StreamForge video player with the metadata panel](docs/screenshot.jpg)

## Features

- Multi-file drag-and-drop upload, with status for each file
- Background transcoding to 1080p and 720p HLS with FFmpeg
- Animated thumbnail previews when you hover a video in the library
- Sign up, log in or continue as guest; only the owner can rename or delete a video
- Stores files on local disk or in S3-compatible storage such as Cloudflare R2

## Tech stack

Django, Django REST Framework, Celery, Redis, FFmpeg, SQLite, Tailwind CSS, hls.js, Plyr, Docker

[Quick start](#quick-start) · [Architecture](#architecture) · [Setup](#setup) · [API](#api) · [Decisions](#decisions)

## Quick start

Needs Python 3.9 or newer, Redis and FFmpeg.

```bash
git clone https://github.com/senku1505/StreamForge.git
cd StreamForge
python3 -m venv venv && . venv/bin/activate
pip install -r requirements.txt packaging
./start.sh
```

Open http://localhost:7860. The committed database lists old videos whose files are not in the repo; see [setup](#common-errors).


## Architecture

```mermaid
flowchart LR
    B[Browser] -->|pages and REST API| W[Django + DRF]
    W -->|video rows, users| D[(SQLite)]
    W -->|job: video id| R[(Redis)]
    R --> C[Celery worker]
    C -->|status, metadata| D
    C -->|ffprobe, ffmpeg| F[Local disk or S3 bucket]
    W -->|raw upload| F
    B -->|HLS playlists and segments| F
```

In local mode Django serves the files under `/media/`. In S3 mode the browser loads them from the bucket.

### Parts

| Part | Code | Job |
| --- | --- | --- |
| Pages | `videos/templates/` | Static templates that call the API with `fetch` |
| API | `videos/views.py` | Auth, upload, list, rename, delete |
| Worker | `videos/tasks.py` | Reads metadata, transcodes, makes images, uploads |
| Model | `videos/models.py` | One `Video` row per upload; `delete()` also removes its files |
| Restore | `videos/management/commands/sync_s3.py` | Rebuilds the database from the bucket at startup (S3 mode) |

### How an upload moves through

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as Django
    participant R as Redis
    participant C as Celery
    B->>W: POST /api/videos/ (file, JWT)
    W->>W: check size (500 MB max), save file and row
    W->>R: queue process_video(id)
    W-->>B: 201, status "pending"
    R->>C: deliver job
    C->>C: analyzing (ffprobe)
    C->>C: transcoding_1080p (both sizes, one ffmpeg run)
    C->>C: generating_assets (thumbnail, sprite sheet)
    C->>W: save paths, status "done" or "failed"
    loop until done or failed
        B->>W: GET /api/videos/{id}/
    end
```

The worker writes to the database directly; it does not call the web server.

### Files in the bucket (S3 mode)

```
raw/<original file name>
hls/<id>/master.m3u8
hls/<id>/1080p/stream.m3u8 and seg000.ts ...
hls/<id>/720p/stream.m3u8 and seg000.ts ...
hls/<id>/metadata.json      used to rebuild the database
thumbnails/<id>.jpg
sprites/<id>.jpg            frames for the hover preview
cleanup_metadata.json       time of the last wipe
```

### Why this design

- **Queue between upload and transcode.** Transcoding is far slower than a request, so the upload returns at once and the page polls for status.
- **HLS.** The video is cut into short segments (about 8 seconds at 30 fps) at two sizes, so the player can switch quality and seek without downloading the whole file.
- **Everything in one container for the demo.** `start.sh` runs Redis, the worker and Gunicorn together, which suits a single Hugging Face Space.
- **Optional object storage.** A Space's disk is rebuilt on restart, so in S3 mode files and a small `metadata.json` per video live in the bucket.

## Setup

### Requirements

- Python 3.9 or newer (the Docker image uses 3.9)
- Redis
- FFmpeg, which includes `ffprobe`

On Ubuntu or Debian:

```bash
sudo apt-get install redis-server ffmpeg
```

### Run

After the [quick start](#quick-start) install, `./start.sh` starts Redis, migrates the database, syncs with S3 if enabled, starts the Celery worker and serves the app with Gunicorn on port 7860.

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

#### Docker

The `Dockerfile` builds the single-container image used for Hugging Face Spaces (port 7860). `docker-compose.yml` runs Redis, web and worker separately on port 8000:

```bash
docker compose up --build
```

Neither Docker path was tested while writing these docs.

#### Admin

```bash
python manage.py createsuperuser
```

Then open `/admin/`.

### Environment variables

All are optional. The app does not read `.env` files by itself. Copy [.env.example](.env.example), edit it, then load it in your shell:

```bash
cp .env.example .env
set -a; . ./.env; set +a
```

| Variable | Default | Use |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | random at each start | Signs login tokens. Keep it secret |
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

Set `DJANGO_SECRET_KEY` on a deployed copy. Without it a random key is made at each start, which logs everyone out on restart.

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(50))'
```

### Deploy to Hugging Face Spaces

The Space builds the `Dockerfile` and serves port 7860. Add the variables above as secrets in the Space settings. `.github/workflows/keep_alive.yml` requests the Space once a day so it does not sleep.

### S3 mode warnings

- Use a bucket that holds nothing else. The wipe deletes all objects in it.
- Every 10 days the next startup wipes the bucket and video rows. It only checks at startup.
- `hls/<id>/metadata.json` contains the uploader's password hash. Do not use S3 mode with real accounts on a publicly readable bucket.

### Common errors

| What you see | Cause and fix |
| --- | --- |
| Upload returns 500, `No module named 'packaging'` | `pip install packaging` |
| Upload returns 500, connection refused | Redis is not running |
| Video stays `pending` | The Celery worker is not running |
| Status is `failed` | Read the worker log; it prints the FFmpeg error |
| Library shows old videos that do not play | They come from the committed `db.sqlite3`. For an empty database: `rm db.sqlite3 && python manage.py migrate` |
| Pages have no styling or the player does not load | Tailwind, Plyr and hls.js come from public CDNs, so the browser needs internet access |

## API

Base URL for `runserver`: `http://127.0.0.1:8000` (`start.sh` uses port 7860). Send the token as `Authorization: Bearer <token>`. Tokens last 7 days. Usernames and passwords must be 6 to 20 characters.

| Method | Path | Auth |
| --- | --- | --- |
| POST | `/api/signup/` | none |
| POST | `/api/login/` | none |
| POST | `/api/login/guest/` | none |
| GET | `/api/videos/` | none |
| POST | `/api/videos/` | token |
| GET | `/api/videos/personal/` | token |
| GET | `/api/videos/<id>/` | none |
| PATCH | `/api/videos/<id>/` | owner |
| DELETE | `/api/videos/<id>/` | owner |

### Sign up and log in

```bash
curl -X POST http://127.0.0.1:8000/api/signup/ \
  -d email=a@example.com -d username=alice1 -d password=secret123
```

`201 Created`

```json
{"token": "eyJhbGciOiJI...", "username": "alice1"}
```

`/api/login/` takes `username` and `password` and returns the same shape with `200`. `/api/login/guest/` takes no body and logs in the shared `demo_guest_user`.

```json
{"error": "invalid username or password"}
```

### Upload

```bash
curl -X POST http://127.0.0.1:8000/api/videos/ \
  -H "Authorization: Bearer $TOKEN" \
  -F title="Life" -F original_file=@Life.mp4
```

Returns `201` with the video in `pending` state. Files over 500 MB are rejected. Without a token:

```json
{"error": "login required to upload"}
```

### Get a video

```bash
curl http://127.0.0.1:8000/api/videos/1/
```

```json
{
  "id": 1,
  "original_size_formatted": "10.60 MB",
  "owner_username": "demo_guest_user",
  "title": "Life",
  "original_file": "http://localhost:8000/media/raw/Life.mp4",
  "hls_master": "http://localhost:8000/media/hls/1/master.m3u8",
  "thumbnail": "http://localhost:8000/media/thumbnails/1.jpg",
  "sprite_sheet": "http://localhost:8000/media/sprites/1.jpg",
  "duration": 12.0,
  "fps": "30.0 fps",
  "codec": "H264",
  "resolution": "1920x1080",
  "bitrate": "7.41 Mbps",
  "status": "done",
  "created_at": "2026-12-29T06:57:31.151440Z",
  "owner": 1
}
```

`status` goes `pending`, `analyzing`, `transcoding_1080p`, `generating_assets`, then `done` or `failed`. `transcoding_720p` exists in the model but is not set, because both sizes are encoded together.

An unknown id returns `404`.

### List

`GET /api/videos/` returns an array of the objects above, newest first. `GET /api/videos/personal/` returns only yours, or `401` with `{"error": "login required"}`.

### Rename and delete

```bash
curl -X PATCH http://127.0.0.1:8000/api/videos/1/ \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title": "Renamed"}'
```

Returns `200` with the updated video.

```bash
curl -X DELETE http://127.0.0.1:8000/api/videos/1/ \
  -H "Authorization: Bearer $TOKEN"
```

Returns `204`. For someone else's video, `403`:

```json
{"error": "you do not own this video"}
```

## Decisions

### Hard problems and trade-offs

**Encoding two sizes without decoding twice.** One FFmpeg run splits the video with `filter_complex` and writes both outputs. The cost is that progress cannot be reported per size.

**iPhone videos with extra tracks.** Only the first audio track is mapped (`0:a:0?`), which skips data tracks FFmpeg cannot decode. Other audio tracks are dropped. The `?` lets silent videos through.

**Speed over file size.** The preset is `ultrafast` with CRF 23. Encoding is quicker but segments are larger than with a slower preset.

**Surviving restarts without a database server.** SQLite is lost when the container is rebuilt, so each video writes `metadata.json` to the bucket and `sync_s3` rebuilds rows from it. It restores title, owner, password hash and technical metadata, but not email or upload date.

**Bounded storage.** Local mode deletes the two oldest videos, whoever owns them, when `media/` passes 5 GB. S3 mode wipes everything after 10 days, checked at startup.

### Known limits

- Guests share one account, so one guest can rename or delete another guest's videos.
- `DEBUG` is always on.
- `metadata.json` in the bucket holds password hashes.
- Update accepts any model field from the owner, not only `title`.
- Both sizes are produced even when the source is smaller, and the master playlist always states 1920x1080 and 1280x720.
- There are no tests.

### What to improve next

1. Read `DEBUG` from the environment, and give each guest their own account.
2. Stop writing password hashes to the bucket; keep the database on persistent storage.
3. Limit updates to `title`.
4. Add `packaging` to `requirements.txt`.
5. Skip renditions larger than the source.
6. Add tests for auth, ownership and the processing task.

## License

[MIT](LICENSE)
