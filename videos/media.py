"""Video maths and file formats. No database or network here, so it is easy to test."""

from dataclasses import dataclass
from pathlib import Path

SEGMENT_SECONDS = 6

# Only real video containers. Without this, a text file dressed up as a video
# (for example an HLS playlist) could make FFmpeg read other files on the worker.
INPUT_FLAGS = [
    "-protocol_whitelist", "file",
    "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi",
]


class BadVideo(Exception):
    """The file itself is the problem, so trying again cannot help."""


@dataclass(frozen=True)
class Info:
    duration: float
    width: int  # as displayed, after rotation
    height: int
    has_audio: bool


@dataclass(frozen=True)
class Quality:
    name: str
    width: int
    height: int
    kbps: int  # upper limit for the video bitrate


def parse_probe(data):
    """Read `ffprobe -show_format -show_streams` output."""
    streams = data.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if video is None or not video.get("width") or not video.get("height"):
        raise BadVideo("This file has no video in it.")
    duration = float(data.get("format", {}).get("duration") or 0)
    if duration <= 0:
        raise BadVideo("This file has no duration.")

    width, height = video["width"], video["height"]
    # Some recordings store non-square pixels; show them at their real shape.
    num, _, den = str(video.get("sample_aspect_ratio", "1:1")).partition(":")
    if num.isdigit() and den.isdigit() and int(num) and int(den):
        width = round(width * int(num) / int(den))
    # Phones store portrait video sideways with a rotation note. FFmpeg turns it.
    rotation = next(
        (d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d),
        video.get("tags", {}).get("rotate", 0),
    )
    if abs(int(float(rotation))) % 180 == 90:
        width, height = height, width

    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    return Info(duration, width, height, has_audio)


def even(number):
    return max(2, int(number) // 2 * 2)


def plan_qualities(width, height):
    """The source size (at most 1080p) plus clearly smaller steps. Never upscales."""
    short, long = sorted((width, height))
    top = even(min(short, 1080))
    sizes = [top] + [step for step in (720, 480) if step <= top * 0.8]
    qualities = []
    for side in sizes:
        other = max(2, round(long * side / short / 2) * 2)  # nearest even number
        w, h = (other, side) if width >= height else (side, other)
        kbps = 5000 if side > 720 else 2800 if side > 480 else 1400
        qualities.append(Quality(f"{side}p", w, h, kbps))
    return qualities


def largest_output(qualities, duration):
    """The most bytes the streams can reasonably take: every quality at its bitrate cap."""
    kbps = sum(q.kbps + 128 for q in qualities)  # 128 for the audio
    return int(kbps * 1000 / 8 * duration)


def transcode_command(source, out_dir, qualities, has_audio):
    """One FFmpeg run: decode once, encode every quality."""
    count = len(qualities)
    graph = [f"[0:v:0]split={count}" + "".join(f"[in{i}]" for i in range(count))]
    for i, q in enumerate(qualities):
        graph.append(f"[in{i}]scale={q.width}:{q.height},setsar=1,format=yuv420p[out{i}]")

    command = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
               "-progress", "pipe:1", "-nostats", *INPUT_FLAGS, "-i", str(source),
               "-filter_complex", ";".join(graph)]
    for i, q in enumerate(qualities):
        folder = Path(out_dir) / q.name
        command += ["-map", f"[out{i}]"]
        if has_audio:
            command += ["-map", "0:a:0", "-c:a", "aac", "-ac", "2", "-b:a", "128k"]
        command += [
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-maxrate", f"{q.kbps}k", "-bufsize", f"{q.kbps * 2}k",
            # A keyframe exactly every 6 s, so every segment really is 6 s.
            "-force_key_frames", f"expr:gte(t,n_forced*{SEGMENT_SECONDS})", "-sc_threshold", "0",
            "-f", "hls", "-hls_time", str(SEGMENT_SECONDS), "-hls_playlist_type", "vod",
            "-hls_segment_filename", str(folder / "seg%03d.ts"), str(folder / "index.m3u8"),
        ]
    return command


def segments(playlist):
    """(seconds, file name) for each segment in a media playlist."""
    found, seconds = [], None
    for line in playlist.splitlines():
        if line.startswith("#EXTINF:"):
            seconds = float(line[len("#EXTINF:"):].split(",")[0])
        elif line and not line.startswith("#") and seconds is not None:
            found.append((seconds, line))
            seconds = None
    return found


def peak_bandwidth(playlist, folder):
    """The highest bits per second of any segment, which is what HLS asks for."""
    rates = [
        (Path(folder) / name).stat().st_size * 8 / max(seconds, 1)
        for seconds, name in segments(playlist)
    ]
    return int(max(rates, default=1))


def signed_playlist(playlist, sign):
    """Swap every segment name for a URL the browser may fetch."""
    return "\n".join(
        line if not line or line.startswith("#") else sign(line) for line in playlist.splitlines()
    ) + "\n"


def master_playlist(renditions):
    lines = ["#EXTM3U", "#EXT-X-VERSION:3"]
    for r in renditions:
        lines.append(f"#EXT-X-STREAM-INF:BANDWIDTH={r.bandwidth},RESOLUTION={r.width}x{r.height}")
        lines.append(f"{r.name}.m3u8")
    return "\n".join(lines) + "\n"


def timestamp(seconds):
    ms = round(seconds * 1000)
    return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def webvtt(lines):
    """(start, end, text) tuples -> a captions file and the plain transcript."""
    cues, words = ["WEBVTT", ""], []
    for start, end, text in lines:
        text = " ".join(text.split())
        if not text or end <= start:
            continue
        words.append(text)
        # "<" and "&" are markup in WebVTT, and "-->" would look like a timing line.
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        cues += [f"{timestamp(start)} --> {timestamp(end)}", safe, ""]
    if not words:
        return "", ""
    return "\n".join(cues), " ".join(words)
