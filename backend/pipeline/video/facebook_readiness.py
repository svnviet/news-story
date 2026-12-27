"""QA gate: is a rendered video complete enough to publish as a Facebook Reel?

Pure checks plus a tiny MP4 header reader (no ffprobe on the host). The
frame size is read from the file itself: job metadata often has no
``resolution`` block, so it cannot prove a render is vertical.
"""

import re
import struct

import requests

MIN_DURATION_SECONDS = 3
MAX_DURATION_SECONDS = 90
MIN_WIDTH, MIN_HEIGHT = 540, 960
ASPECT_RATIO = 9 / 16
MIN_FPS, MAX_FPS = 23.9, 60.1
VIDEO_CODECS = {"avc1", "avc3", "hvc1", "hev1", "vp09", "av01"}
_YOUTUBE_ONLY = re.compile(r"youtube\.com|youtu\.be|#shorts|đăng ký kênh", re.IGNORECASE)


def _boxes(data: bytes, start: int = 0, end: int | None = None):
    end = len(data) if end is None else end
    while start + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, start)
        header = 8
        if size == 1:
            size, header = struct.unpack_from(">Q", data, start + 8)[0], 16
        elif size == 0:
            size = end - start
        if size < header:
            return
        yield kind.decode("latin-1"), start + header, min(start + size, end)
        start += size


def _find(data: bytes, start: int, end: int, *path: str):
    for kind, body, stop in _boxes(data, start, end):
        if kind == path[0]:
            return (body, stop) if len(path) == 1 else _find(data, body, stop, *path[1:])
    return None


def _timing(data: bytes, body: int) -> tuple[int, int]:
    """(timescale, duration) of an mvhd/mdhd box."""
    if data[body] == 1:
        return struct.unpack_from(">IQ", data, body + 20)
    return struct.unpack_from(">II", data, body + 12)


def parse_moov(moov: bytes) -> dict:
    """Facts from the *body* of a moov box."""
    info = {"duration_seconds": None, "width": None, "height": None,
            "fps": None, "video_codec": None, "has_audio": False}
    for kind, body, stop in _boxes(moov):
        if kind == "mvhd":
            scale, duration = _timing(moov, body)
            info["duration_seconds"] = duration / scale if scale else None
        if kind != "trak":
            continue
        handler = _find(moov, body, stop, "mdia", "hdlr")
        handler_type = moov[handler[0] + 8 : handler[0] + 12] if handler else b""
        if handler_type == b"soun":
            info["has_audio"] = True
        if handler_type != b"vide":
            continue
        tkhd = _find(moov, body, stop, "tkhd")
        if tkhd:
            width, height = (v >> 16 for v in struct.unpack_from(">II", moov, tkhd[1] - 8))
            matrix_a = struct.unpack_from(">i", moov, tkhd[1] - 44)[0]
            if matrix_a == 0:  # rotated 90/270 degrees
                width, height = height, width
            info["width"], info["height"] = width, height
        stsd = _find(moov, body, stop, "mdia", "minf", "stbl", "stsd")
        if stsd:
            info["video_codec"] = moov[stsd[0] + 12 : stsd[0] + 16].decode("latin-1")
        mdhd = _find(moov, body, stop, "mdia", "mdhd")
        stts = _find(moov, body, stop, "mdia", "minf", "stbl", "stts")
        if mdhd and stts:
            scale, duration = _timing(moov, mdhd[0])
            count = struct.unpack_from(">I", moov, stts[0] + 4)[0]
            samples = sum(
                struct.unpack_from(">I", moov, stts[0] + 8 + 8 * i)[0] for i in range(count)
            )
            info["fps"] = samples * scale / duration if duration else None
    return info


def probe_mp4(read_range) -> dict:
    """``read_range(start, length) -> bytes``. Walks the top-level boxes so
    only headers and moov are downloaded, wherever moov sits."""
    offset = 0
    for _ in range(64):
        header = read_range(offset, 16)
        if len(header) < 8:
            break
        size, kind = struct.unpack_from(">I4s", header)
        header_size = 8
        if size == 1:
            size, header_size = struct.unpack_from(">Q", header, 8)[0], 16
        if kind == b"moov":
            return parse_moov(read_range(offset + header_size, size - header_size))
        if size < header_size:
            break
        offset += size
    raise ValueError("not an MP4 or no moov box")


def probe_url(url: str, headers: dict | None = None) -> tuple[dict, int]:
    """probe_mp4() over HTTP Range requests; also returns the file's size."""
    total = 0

    def read_range(start, length):
        nonlocal total
        response = requests.get(
            url,
            headers={**(headers or {}), "Range": f"bytes={start}-{start + length - 1}"},
            timeout=60,
            stream=True,
        )
        response.raise_for_status()
        if response.status_code != 206:
            response.close()
            raise ValueError("server ignored Range")
        total = int(response.headers["Content-Range"].rsplit("/", 1)[1])
        return response.content

    info = probe_mp4(read_range)
    return info, total


def check_facebook_reel(job: dict, *, title: str, description: str,
                        thumbnail_url: str | None = None, video: dict | None = None,
                        actual_size: int | None = None) -> dict:
    """``video`` is probe_mp4() of the file Facebook would receive; without
    it the result fails, since the frame cannot be verified."""
    errors, warnings = [], []

    for field in ("vimo_project_id", "video_checksum", "video_file_size", "duration_seconds"):
        if not job.get(field):
            errors.append(f"missing {field}")
    if not (title or "").strip() or title == "Untitled":
        errors.append("missing title")
    if not (description or "").strip():
        errors.append("missing description")
    elif _YOUTUBE_ONLY.search(description):
        warnings.append("description has YouTube-only text (links, #Shorts, subscribe)")
    if not thumbnail_url:
        warnings.append("no thumbnail")

    if video is None:
        errors.append("video file not verified")
        return {"passed": False, "errors": errors, "warnings": warnings}

    duration = video.get("duration_seconds") or 0
    if not MIN_DURATION_SECONDS <= duration <= MAX_DURATION_SECONDS:
        errors.append(
            f"duration {duration:.1f}s outside {MIN_DURATION_SECONDS}-{MAX_DURATION_SECONDS}s"
        )
    width, height = video.get("width") or 0, video.get("height") or 0
    if not (width and height):
        errors.append("no video track")
    elif abs(width / height - ASPECT_RATIO) > 0.01:
        errors.append(f"frame {width}x{height} is not 9:16")
    elif width < MIN_WIDTH or height < MIN_HEIGHT:
        errors.append(f"frame {width}x{height} below {MIN_WIDTH}x{MIN_HEIGHT}")
    fps = video.get("fps")
    if not fps or not MIN_FPS <= fps <= MAX_FPS:
        errors.append(f"frame rate {fps and round(fps, 1)} outside 24-60 fps")
    if video.get("video_codec") not in VIDEO_CODECS:
        errors.append(f"unsupported video codec {video.get('video_codec')}")
    if not video.get("has_audio"):
        warnings.append("no audio track")
    if actual_size and job.get("video_file_size") and actual_size != job["video_file_size"]:
        errors.append("file size differs from the stored render (stale checksum)")

    return {"passed": not errors, "errors": errors, "warnings": warnings}
