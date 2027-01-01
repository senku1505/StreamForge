# StreamForge

Upload a video and share it as an adaptive stream, at 1080p or whatever the source allows.

![A video playing in the StreamForge player](docs/screenshot.jpg)

[Features](#features) · [Quick start](#quick-start) · [Architecture](#architecture) · [How it works](#how-it-works) · [Player](#player) · [Speed](#speed) · [Deploy](#deploy) · [API](#api) · [Decisions](#decisions)

## Features

- Watchable early: the smallest quality is published first, while the rest is still encoding
- HLS in up to three qualities that never upscale the source, cut into 6-second segments
- Its own player: quality picker with auto switching, playback speed, screenshots, keyboard shortcuts and frame previews on the timeline
- Public, unlisted and private videos, with share links, search and view counts
- Live progress, automatic retries, and a retry button when a job still fails
- Guest accounts, one per visitor, whose videos expire after 48 hours

## Tech stack

Django, Django REST Framework, Postgres, FFmpeg, S3-compatible storage (Cloudflare R2), hls.js, vanilla JavaScript, Vercel, Docker

## Quick start

Needs Python 3.10 or newer and FFmpeg.

```bash
git clone https://github.com/senku1505/StreamForge.git
cd StreamForge
python3 -m venv venv && . venv/bin/activate
pip install -r requirements-dev.txt
./scripts/dev.sh
```

Open http://127.0.0.1:8000. This runs a stand-in for R2, the website and the worker, with a SQLite database. Each start is a fresh one.

## Architecture

```mermaid
flowchart LR
    B[Browser] -->|pages, JSON API, playlists| V[Django on Vercel]
    B -->|upload and segments, signed URLs| S[(Private R2 bucket)]
    V --> P[(Postgres on Neon)]
    V -->|POST /wake| W[Worker on Hugging Face]
    W -->|claim job, progress| P
    W -->|download source, upload streams| S
```

| Part | Code | Job |
| --- | --- | --- |
| Pages | `videos/pages.py`, `templates/`, `static/` | HTML, playlists, the player (`static/videos/player.js`) |
| API | `videos/api.py` | Accounts, uploads, library, editing |
| Queue | `videos/queue.py` | Claim, progress, retry, take over |
| Worker | `videos/management/commands/worker.py` | Waits to be woken, runs jobs |
| Pipeline | `videos/transcode.py`, `media.py` | FFmpeg |
| Storage | `videos/storage.py` | Every bucket call, including signing |
| Housekeeping | `videos/cleanup.py` | Removes expired and unfinished uploads and stray files |

## How it works

### Upload

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant S as R2
    participant W as Worker
    B->>A: POST /api/videos/ (title, size)
    A->>A: check limits, create row "uploading"
    A-->>B: signed upload URL
    B->>S: PUT the file
    B->>A: POST /api/videos/{id}/uploaded/
    A->>S: is it there, and the right size?
    A->>W: POST /wake
    W->>W: claim the job
    W->>S: smallest quality and previews
    Note over B,S: watchable from here
    W->>S: higher qualities
    W->>W: mark done
    B->>A: GET /api/videos/{id}/ every 2 s
```

The file never passes through the website, because Vercel limits request bodies to 4.5 MB.

### The job queue

The videos table is the queue. A worker takes a job with `SELECT ... FOR UPDATE SKIP LOCKED`, so two workers never take the same one and neither waits for the other.

```
uploading -> queued -> processing -> done
                ^          |
                +-- retry -+--> failed
```

- While working it updates `heartbeat_at`. A job with no heartbeat for 5 minutes is taken over.
- Each claim increases `attempts`. Later writes must match it, so a replaced or deleted job's old worker stops.
- A failure is retried after 30, then 60 seconds, three attempts in all. A file that is not a video fails at once.

### Encoding

Two FFmpeg runs: the smallest quality first, which is published at once, then the larger ones together, decoding once for both. A keyframe is forced every 6 seconds so segments are exactly that long. Progress comes from FFmpeg's `-progress` output. Phone rotation and non-square pixels are handled before choosing sizes.

### Playback

The bucket is private. The browser asks Django for a playlist; Django checks who may watch and answers with a signed URL for every segment, valid for 6 hours. Signing is local calculation, with no call to storage.

### Why the worker sleeps

Neon's free database sleeps after a few idle minutes and has a monthly compute allowance. A worker polling every few seconds would keep it awake all month. Instead the website wakes the worker, which drains the queue and then waits, looking on its own only every 30 minutes or when a retry is due.

## Player

The stream is plain HLS and [hls.js](https://github.com/video-dev/hls.js) picks the quality from how fast segments arrive. The controls are the site's own, in `player.js`.

| Key | Action |
| --- | --- |
| Space or K | Play or pause |
| ← → | Back or forward 5 seconds (J and L: 10) |
| ↑ ↓ | Volume |
| 0 to 9 | Jump to that tenth of the video |
| < > | Slower or faster (0.5× to 2×) |
| F, M | Full screen, mute |
| S | Save the current frame as a PNG |

A quality chosen by hand applies from the next segment, so within 6 seconds. A screenshot has the resolution that is playing. Where a browser plays HLS without `hls.js`, the quality picker is hidden.

## Speed

Measured on 2 CPU cores, which is what a free Hugging Face Space gives, with a 60-second 1080p clip (59 MB). The machine was not a Space, so expect different numbers there.

| | Watchable after | Everything done after |
| --- | --- | --- |
| All qualities at once | 71 s | 71 s |
| Smallest quality first (now) | 19 s | 72 s |

Also: segments upload eight at a time, preview frames are cut from the small stream and not the upload (1.3 s instead of 6.3 s), and the worker is woken when an upload starts, so a sleeping one boots in the meantime. The `veryfast` encoding preset is used; `superfast` was 24% quicker but made files 15% bigger, and storage is the scarce free resource.

## Security

- Session cookie login, with CSRF checks on login, sign-up and every signed-in write
- A Content Security Policy that allows only the site's own scripts
- Pages build elements with `textContent`, never from HTML strings
- FFmpeg may only open video containers and local files, so a playlist disguised as a video cannot make it read other files
- Private videos answer `404` to everyone else; links use random ids
- Rate limits on sign-up, login, guest accounts, uploads and view counts

## Deploy

All of this has free plans. R2 bills beyond its free allowance, which is why the app caps storage at 8 GB.

### 1. Database

Create a project at [neon.com](https://neon.com), region Singapore (to match `vercel.json`). Copy the **pooled** connection string.

### 2. Storage

In Cloudflare R2 create a bucket named `streamforge`, keep it private, and create an API token with Object Read and Write for it. In the bucket's **Settings → CORS policy** paste this, with your site's address:

```json
[{"AllowedOrigins": ["https://your-app.vercel.app"], "AllowedMethods": ["GET", "PUT"], "AllowedHeaders": ["content-type"], "MaxAgeSeconds": 3600}]
```

### 3. Worker

In the Space's **Settings → Variables and secrets** add `DJANGO_SECRET_KEY`, `DATABASE_URL`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_BUCKET` and `WORKER_SECRET`.

In GitHub add a repository secret `HF_TOKEN` (a Hugging Face token with write access), then run **Actions → Deploy worker** (GitHub shows that button only once the workflow is on `main`). This replaces whatever the Space was running. The worker creates the database tables when it starts.

### 4. Website

Import the repository at [vercel.com/new](https://vercel.com/new). Add the same variables, plus `WORKER_URL` (your Space's `https://....hf.space` address), then deploy. Put the final address in the CORS policy from step 2.

### 5. Admin (optional)

From your computer, with the production `DATABASE_URL` and other variables set:

```bash
python manage.py createsuperuser
```

Then open `/admin/`. Use a long password: that page has no rate limit.

## Environment variables

See [.env.example](.env.example).

| Variable | Where | Use |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | both | Signs sessions. Required |
| `DATABASE_URL` | both | Postgres connection. Required |
| `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_BUCKET` | both | Storage |
| `WORKER_SECRET` | both | Protects `/wake` |
| `WORKER_URL` | website | Where to send the wake-up |
| `ALLOWED_HOSTS` | website | Add your own domain here |
| `MAX_UPLOAD_MB` (200), `MAX_DURATION_SECONDS` (600), `STORAGE_CAP_GB` (8) | website and worker | Limits |
| `VIDEOS_PER_USER` (10), `VIDEOS_PER_GUEST` (3), `GUEST_TTL_HOURS` (48) | website | Limits |

## Common errors

| What you see | Cause and fix |
| --- | --- |
| Video stays at "Waiting for the worker" | Check the Space is running, `WORKER_URL` is right and `WORKER_SECRET` matches |
| "The upload failed" in the browser | The bucket's CORS policy does not list your site |
| Thumbnail shows but the video will not play | Same: CORS also covers segment downloads |
| `Set DATABASE_URL` at startup | The variable is missing |
| "The free storage for this demo is full" | Delete videos, or raise `STORAGE_CAP_GB` and accept R2 charges |

## API

Login uses the session cookie. Every `POST`, `PATCH` and `DELETE` needs the `csrftoken` cookie's value in an `X-CSRFToken` header.

| Method | Path | Who |
| --- | --- | --- |
| POST | `/api/signup/`, `/api/login/`, `/api/guest/`, `/api/logout/` | anyone |
| GET | `/api/videos/?q=&page=` | anyone: public videos |
| POST | `/api/videos/` | signed in: start an upload |
| GET | `/api/videos/mine/` | signed in |
| GET | `/api/videos/{id}/` | anyone allowed to watch |
| PATCH, DELETE | `/api/videos/{id}/` | owner |
| POST | `/api/videos/{id}/uploaded/`, `/retry/` | owner |
| POST | `/api/videos/{id}/view/` | anyone allowed to watch |
| GET | `/v/{id}/master.m3u8`, `/v/{id}/720p.m3u8` | anyone allowed to watch |

### Start an upload

`POST /api/videos/` with `{"title": "Demo", "filename": "demo.mp4", "size": 1000}`, then `PUT` the file to `upload_url` with `Content-Type: application/octet-stream`.

```json
{
  "video": {"id": "Gtjs3oZOqho", "title": "Demo", "visibility": "unlisted", "status": "uploading", "progress": 0},
  "upload_url": "https://…/streamforge/sources/Gtjs3oZOqho.mp4?X-Amz-…"
}
```

`playable` turns true as soon as one quality can be watched, before `status` is `done`. `video` also holds `owner`, `mine`, `stage`, `duration`, `width`, `height`, `views`, `thumbnail`, `sprite`, `created_at`, `expires_at`, and for the owner `error` and `can_retry`.

### Master playlist

```
#EXTM3U
#EXT-X-VERSION:3
#EXT-X-STREAM-INF:BANDWIDTH=5308368,RESOLUTION=1920x1080
1080p.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=1419776,RESOLUTION=1280x720
720p.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=633184,RESOLUTION=854x480
480p.m3u8
```

### Errors

```json
{"error": "Guests can share by link. Create an account to publish."}
```

`400` bad input or over a limit, `401` wrong password, `403` not signed in or missing CSRF token, `404` not found or not allowed, `429` too many attempts.

## Decisions

| Choice | Instead of | Why, and what it costs |
| --- | --- | --- |
| Queue in Postgres | Celery and Redis | One service fewer and jobs survive restarts. Would not suit very high job rates |
| Private bucket with signed URLs | Public bucket | Real private videos. An issued link still works until it expires |
| Upload straight to storage | Through the API | Works around the 4.5 MB limit. Needs a CORS rule and a second "uploaded" call |
| Session cookies | JWT in `localStorage` | Scripts cannot read the cookie, and logout is immediate. Needs CSRF handling |
| Publish the smallest quality first | Publishing everything together | Watchable about four times sooner. The upload is decoded twice |
| Delete the source after success | Keeping it | Saves storage. Cannot re-encode later |
| Guests cannot publish | Open publishing | Strangers cannot put content on the front page |

**Limits.** One worker handles one video at a time, so uploads wait in line. The worker sleeps after 48 idle hours unless the daily ping works. Before encoding, the worker checks that the largest possible output still fits under the storage cap, so it can refuse a video that would in fact have fitted.

**No captions.** They were built with Whisper and removed: the model small enough for a free CPU wrote Hindi speech in Urdu script, and the best one tried still got about four Hindi words in ten wrong.

**Next.** Several workers, an encoding preset chosen by video length, password reset, and reporting of abusive videos.

## Tests

```bash
pip install -r requirements-dev.txt
DJANGO_DEBUG=1 python manage.py test videos
```

They cover accounts, who may see and change what, upload limits, the queue (including two workers on Postgres) and the real FFmpeg pipeline on a generated clip. GitHub Actions runs them against Postgres.

## License

[MIT](LICENSE)
