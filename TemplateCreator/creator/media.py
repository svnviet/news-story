"""What can be measured from a video without a model: size, length and speech. No images are taken."""

import os
from functools import lru_cache
from pathlib import Path

import av

MAX_SECONDS = 30 * 60


class MediaError(Exception):
    pass


def analyse(path: Path) -> dict:
    try:
        with av.open(str(path)) as container:
            if not container.streams.video:
                raise MediaError("file has no video stream")
            duration = float(container.duration or 0) / av.time_base
            if duration > MAX_SECONDS:
                raise MediaError(f"video is longer than {MAX_SECONDS // 60} minutes")
            codec = container.streams.video[0].codec_context
            width, height = codec.width, codec.height
            has_audio = bool(container.streams.audio)
    except av.error.FFmpegError as exc:
        raise MediaError(f"cannot read video: {exc}") from exc
    transcript = transcribe(path) if has_audio else []
    words = sum(len(s["text"].split()) for s in transcript)
    spoken = sum(s["end"] - s["start"] for s in transcript)
    return {
        "duration_seconds": round(duration, 1),
        "width": width,
        "height": height,
        "word_count": words,
        "words_per_second": round(words / spoken, 2) if spoken else 0,
        "transcript": transcript,
    }


@lru_cache(maxsize=1)
def _whisper():
    from faster_whisper import WhisperModel

    return WhisperModel(os.environ.get("WHISPER_MODEL", "small"), device="cpu", compute_type="int8")


def transcribe(path: Path) -> list[dict]:
    segments, _ = _whisper().transcribe(str(path), language="vi", vad_filter=True)
    return [{"start": round(s.start, 1), "end": round(s.end, 1), "text": s.text.strip()} for s in segments]
