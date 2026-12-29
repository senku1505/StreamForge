# Architecture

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

## Parts

| Part | Code | Job |
| --- | --- | --- |
| Pages | `videos/templates/` | Static templates that call the API with `fetch` |
| API | `videos/views.py` | Auth, upload, list, rename, delete |
| Worker | `videos/tasks.py` | Reads metadata, transcodes, makes images, uploads |
| Model | `videos/models.py` | One `Video` row per upload; `delete()` also removes its files |
| Restore | `videos/management/commands/sync_s3.py` | Rebuilds the database from the bucket at startup (S3 mode) |

## How an upload moves through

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

## Why this design

- **Queue between upload and transcode.** Transcoding is far slower than a request, so the upload returns at once and the page polls for status.
- **HLS.** The video is cut into short segments (about 8 seconds at 30 fps) at two sizes, so the player can switch quality and seek without downloading the whole file.
- **Everything in one container for the demo.** `start.sh` runs Redis, the worker and Gunicorn together, which suits a single Hugging Face Space.
- **Optional object storage.** A Space's disk is rebuilt on restart, so in S3 mode files and a small `metadata.json` per video live in the bucket.
