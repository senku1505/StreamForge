"""Speech to text with Whisper, on the worker only."""

from functools import lru_cache
from importlib.util import find_spec

from django.conf import settings


def available():
    return find_spec("faster_whisper") is not None


@lru_cache
def model():
    from faster_whisper import WhisperModel

    return WhisperModel(settings.WHISPER_MODEL, device="cpu", compute_type="int8")


def transcribe(audio_path, on_progress):
    """Return ([(start, end, text)], language code)."""
    # The voice filter skips silence, where Whisper tends to invent words.
    found, info = model().transcribe(str(audio_path), vad_filter=True)
    lines = []
    for segment in found:  # work happens as we loop
        lines.append((segment.start, segment.end, segment.text))
        on_progress(min(1.0, segment.end / info.duration) if info.duration else 0)
    return lines, info.language
