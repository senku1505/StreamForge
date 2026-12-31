"""Turn one uploaded file into HLS, a thumbnail, a preview sprite and captions."""

import json
import logging
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Sum

from . import captions, media, queue, storage
from .models import Rendition, Video

log = logging.getLogger(__name__)

SPRITE_COLUMNS = SPRITE_ROWS = 5
FFMPEG_TIMEOUT = 45 * 60
UPLOAD_THREADS = 8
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


def make_images(source, small, folder, duration):
    """A thumbnail from the upload, and 25 frames for the hover preview.

    The frames come from the smallest stream we just made: it is much cheaper to
    decode than the upload.
    """
    common = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error"]
    ffmpeg([*common, *media.INPUT_FLAGS, "-ss", str(min(1.0, duration / 2)), "-i", str(source),
            "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4",
            str(folder / "thumb.jpg")])
    joined = folder.parent / "preview.ts"  # our own segments, so no format guessing
    with joined.open("wb") as out:
        for _, name in media.segments((small / "index.m3u8").read_text()):
            out.write((small / name).read_bytes())
    frames = SPRITE_COLUMNS * SPRITE_ROWS
    filters = (
        f"fps={frames}/{duration:.3f},scale=160:90:force_original_aspect_ratio=decrease,"
        f"pad=160:90:-1:-1,tile={SPRITE_COLUMNS}x{SPRITE_ROWS}"
    )
    ffmpeg([*common, "-protocol_whitelist", "file", "-f", "mpegts", "-i", str(joined),
            "-map", "0:v:0", "-vf", filters, "-frames:v", "1", "-q:v", "5",
            str(folder / "sprite.jpg")])


def make_captions(source, folder, video):
    """Captions are a bonus: if they fail, the video is still published."""
    if not captions.available():
        return "", "", ""
    report = reporter(video, "captions", 90, 99)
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


def upload(video, out, files, report):
    """Send files to storage several at a time: there are many small segments."""
    with ThreadPoolExecutor(UPLOAD_THREADS) as pool:
        jobs = [
            pool.submit(storage.upload, path, video.prefix + path.relative_to(out).as_posix(),
                        TYPES[path.suffix])
            for path in files
        ]
        try:
            for number, job in enumerate(as_completed(jobs), 1):
                job.result()
                report(number / len(jobs))  # database writes stay on this thread
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise


def publish(video, out, qualities, report, extra_files=(), **fields):
    """Upload these qualities and make them playable."""
    renditions, files = [], list(extra_files)
    for quality in qualities:
        folder = out / quality.name
        playlist = (folder / "index.m3u8").read_text()
        renditions.append(
            Rendition(
                video=video, name=quality.name, width=quality.width, height=quality.height,
                playlist=playlist, bandwidth=media.peak_bandwidth(playlist, folder),
            )
        )
        files += sorted(folder.glob("*.ts"))
    upload(video, out, files, report)
    with transaction.atomic():
        queue.update(video, **fields)  # first, so nothing is written if the job was lost
        Rendition.objects.filter(video=video, name__in=[q.name for q in qualities]).delete()
        Rendition.objects.bulk_create(renditions)


def encode(source, out, qualities, info, report):
    for quality in qualities:
        (out / quality.name).mkdir()
    ffmpeg(media.transcode_command(source, out, qualities, info.has_audio), info.duration, report)


def process(video):
    """Do one claimed job. The caller handles errors.

    The smallest quality is published first, so the video can be watched while the
    bigger ones are still being encoded.
    """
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
        smallest, larger = qualities[-1:], qualities[:-1]

        encode(source, out, smallest, info, reporter(video, "transcoding", 5, 25))
        queue.update(video, stage="thumbnails", progress=25)
        make_images(source, out / smallest[0].name, out, info.duration)
        publish(
            video, out, smallest, reporter(video, "uploading", 27, 30),
            extra_files=[out / "thumb.jpg", out / "sprite.jpg"],
            duration=info.duration, width=info.width, height=info.height,
        )

        if larger:
            encode(source, out, larger, info, reporter(video, "improving", 30, 80))
            publish(video, out, larger, reporter(video, "uploading", 80, 90))

        vtt, transcript, language = ("", "", "")
        if info.has_audio:
            vtt, transcript, language = make_captions(source, tmp, video)

        source_key = video.source_key
        queue.update(
            video, status=queue.Status.DONE, stage="", progress=100, error="",
            captions=vtt, transcript=transcript, language=language,
            size_bytes=sum(p.stat().st_size for p in out.rglob("*") if p.suffix in TYPES),
            source_key="",
        )
        storage.delete(source_key)  # only the streams are needed now
