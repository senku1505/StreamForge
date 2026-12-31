"""Turn one uploaded file into HLS, a thumbnail, a preview sprite and captions."""

import json
import logging
import subprocess
import tempfile
import threading
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Sum

from . import captions, media, queue, storage
from .models import Rendition, Video

log = logging.getLogger(__name__)

SPRITE_COLUMNS = SPRITE_ROWS = 5
FFMPEG_TIMEOUT = 45 * 60
TYPES = {".ts": "video/mp2t", ".jpg": "image/jpeg"}


def probe(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", *media.INPUT_FLAGS, "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        raise media.BadVideo("This is not a video file we can read. Use MP4, MOV, WebM, MKV or AVI.")
    return media.parse_probe(json.loads(result.stdout))


def ffmpeg(command, duration=None, on_progress=None):
    """Run FFmpeg, reporting how far it is from its `-progress` output."""
    with tempfile.TemporaryFile("w+") as errors:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True)
        killer = threading.Timer(FFMPEG_TIMEOUT, process.kill)
        killer.start()
        try:
            for line in process.stdout:
                key, _, value = line.strip().partition("=")
                if on_progress and duration and key == "out_time_us" and value.isdigit():
                    on_progress(min(1.0, int(value) / 1_000_000 / duration))
            process.wait()
        finally:
            killer.cancel()
            if process.poll() is None:  # we are leaving early
                process.kill()
                process.wait()
        if process.returncode != 0:
            errors.seek(0)
            log.error("ffmpeg failed: %s", errors.read()[-2000:])
            raise RuntimeError("Transcoding failed.")


def reporter(video, stage, start, end):
    """Map a 0..1 fraction of one step onto the overall percentage."""
    last = {"percent": None}

    def report(fraction):
        percent = int(start + (end - start) * fraction)
        if percent != last["percent"]:  # at most one write per percent
            last["percent"] = percent
            queue.update(video, stage=stage, progress=percent)

    report(0)
    return report


def make_images(source, folder, duration):
    common = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *media.INPUT_FLAGS]
    ffmpeg([*common, "-ss", str(min(1.0, duration / 2)), "-i", str(source), "-map", "0:v:0",
            "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(folder / "thumb.jpg")])
    # 25 frames spread over the whole video, for the hover preview.
    frames = SPRITE_COLUMNS * SPRITE_ROWS
    filters = (
        f"fps={frames}/{duration:.3f},scale=160:90:force_original_aspect_ratio=decrease,"
        f"pad=160:90:-1:-1,tile={SPRITE_COLUMNS}x{SPRITE_ROWS}"
    )
    ffmpeg([*common, "-i", str(source), "-map", "0:v:0", "-vf", filters,
            "-frames:v", "1", "-q:v", "5", str(folder / "sprite.jpg")])


def make_captions(source, folder, video):
    """Captions are a bonus: if they fail, the video is still published."""
    if not captions.available():
        return "", "", ""
    report = reporter(video, "captions", 72, 90)
    try:
        audio = folder / "audio.wav"
        ffmpeg(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
                *media.INPUT_FLAGS, "-i", str(source), "-map", "0:a:0",
                "-ac", "1", "-ar", "16000", str(audio)])
        lines, language = captions.transcribe(audio, report)
        audio.unlink()
        vtt, transcript = media.webvtt(lines)
        return vtt, transcript, language if vtt else ""
    except queue.LostClaim:
        raise
    except Exception:
        log.exception("captions failed for %s", video.public_id)
        return "", "", ""


def check_room(video, needed):
    """The upload check only knew the file's size. The streams can be much bigger."""
    others = Video.objects.exclude(pk=video.pk).aggregate(total=Sum("size_bytes"))["total"] or 0
    if others + needed > settings.STORAGE_CAP_BYTES:
        raise media.BadVideo("The free storage for this demo is full. Please try again later.")


def process(video):
    """Do one claimed job. The caller handles errors."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source, out = tmp / "source", tmp / "out"
        out.mkdir()

        queue.update(video, stage="downloading", progress=1)
        storage.download(video.source_key, source)

        queue.update(video, stage="analyzing", progress=4)
        info = probe(source)
        if info.duration > settings.MAX_DURATION_SECONDS:
            minutes = settings.MAX_DURATION_SECONDS // 60
            raise media.BadVideo(f"Videos can be at most {minutes} minutes long.")

        qualities = media.plan_qualities(info.width, info.height)
        check_room(video, media.largest_output(qualities, info.duration))
        for quality in qualities:
            (out / quality.name).mkdir()
        ffmpeg(
            media.transcode_command(source, out, qualities, info.has_audio),
            info.duration,
            reporter(video, "transcoding", 5, 70),
        )

        queue.update(video, stage="thumbnails", progress=70)
        make_images(source, out, info.duration)

        vtt, transcript, language = ("", "", "")
        if info.has_audio:
            vtt, transcript, language = make_captions(source, tmp, video)

        renditions = []
        for quality in qualities:
            playlist = (out / quality.name / "index.m3u8").read_text()
            renditions.append(
                Rendition(
                    video=video, name=quality.name, width=quality.width, height=quality.height,
                    playlist=playlist,
                    bandwidth=media.peak_bandwidth(playlist, out / quality.name),
                )
            )

        report = reporter(video, "uploading", 90, 99)
        files = [p for p in sorted(out.rglob("*")) if p.suffix in TYPES]
        for number, path in enumerate(files, 1):
            key = video.prefix + path.relative_to(out).as_posix()
            storage.upload(path, key, TYPES[path.suffix])
            report(number / len(files))
        stored = sum(p.stat().st_size for p in files)

        source_key = video.source_key
        with transaction.atomic():
            queue.update(  # first, so nothing is written if the job was lost
                video, status=queue.Status.DONE, stage="", progress=100, error="",
                duration=info.duration, width=info.width, height=info.height,
                captions=vtt, transcript=transcript, language=language,
                size_bytes=stored, source_key="",
            )
            Rendition.objects.filter(video=video).delete()
            Rendition.objects.bulk_create(renditions)
        storage.delete(source_key)  # only the streams are needed now
