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

## Quick start

Needs Python 3.9 or newer, Redis and FFmpeg.

```bash
git clone https://github.com/senku1505/StreamForge.git
cd StreamForge
python3 -m venv venv && . venv/bin/activate
pip install -r requirements.txt packaging
./start.sh
```

Open http://localhost:7860. The committed database lists old videos whose files are not in the repo; see [setup](docs/setup.md#common-errors).

## Docs

- [Architecture](docs/architecture.md)
- [Setup](docs/setup.md)
- [API](docs/api.md)
- [Decisions](docs/decisions.md)

## License

[MIT](LICENSE)
