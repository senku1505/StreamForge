# API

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

## Sign up and log in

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

## Upload

```bash
curl -X POST http://127.0.0.1:8000/api/videos/ \
  -H "Authorization: Bearer $TOKEN" \
  -F title="Life" -F original_file=@Life.mp4
```

Returns `201` with the video in `pending` state. Files over 500 MB are rejected. Without a token:

```json
{"error": "login required to upload"}
```

## Get a video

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

## List

`GET /api/videos/` returns an array of the objects above, newest first. `GET /api/videos/personal/` returns only yours, or `401` with `{"error": "login required"}`.

## Rename and delete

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
