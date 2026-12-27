import struct

from pipeline.video.facebook_readiness import check_facebook_reel, probe_mp4


def box(kind, body):
    return struct.pack(">I4s", len(body) + 8, kind) + body


def mp4(width=1080, height=1920, seconds=45, fps=30, moov_last=True, rotated=False):
    mvhd = box(b"mvhd", struct.pack(">IIIII", 0, 0, 0, 1000, seconds * 1000) + bytes(80))
    a, b = (0, 0x10000) if rotated else (0x10000, 0)
    matrix = struct.pack(">9i", a, b, 0, -b, a, 0, 0, 0, 0x40000000)
    tkhd = box(b"tkhd", bytes(40) + matrix + struct.pack(">II", width << 16, height << 16))

    def trak(handler, extra=b"", head=b""):
        hdlr = box(b"hdlr", bytes(8) + handler + bytes(13))
        return box(b"trak", head + box(b"mdia", hdlr + extra))

    mdhd = box(b"mdhd", struct.pack(">IIIII", 0, 0, 0, fps * 100, seconds * fps * 100) + bytes(4))
    stsd = box(b"stsd", struct.pack(">III4s", 0, 1, 16, b"avc1"))
    stts = box(b"stts", struct.pack(">IIII", 0, 1, seconds * fps, 100))
    video = trak(b"vide", mdhd + box(b"minf", box(b"stbl", stsd + stts)), tkhd)
    moov = box(b"moov", mvhd + video + trak(b"soun"))
    mdat = box(b"mdat", bytes(1000))
    ftyp = box(b"ftyp", b"isom")
    return ftyp + (mdat + moov if moov_last else moov + mdat)


def probe(data):
    return probe_mp4(lambda start, length: data[start : start + length])


JOB = {"vimo_project_id": "p", "video_checksum": "c", "video_file_size": 10, "duration_seconds": 45}


def check(video, job=JOB, **overrides):
    args = {"title": "Tiêu đề", "description": "Nội dung", "thumbnail_url": "http://t", **overrides}
    return check_facebook_reel(job, video=video, **args)


def test_probe_reads_frame_duration_and_tracks_wherever_moov_is():
    for moov_last in (True, False):
        info = probe(mp4(moov_last=moov_last))
        assert (info["width"], info["height"], info["duration_seconds"]) == (1080, 1920, 45)
        assert (round(info["fps"]), info["video_codec"], info["has_audio"]) == (30, "avc1", True)


def test_probe_applies_rotation():
    info = probe(mp4(1920, 1080, rotated=True))
    assert (info["width"], info["height"]) == (1080, 1920)


def test_vertical_short_video_passes():
    assert check(probe(mp4())) == {"passed": True, "errors": [], "warnings": []}


def test_landscape_and_long_video_fail():
    errors = check(probe(mp4(1920, 1080, seconds=197)))["errors"]
    assert errors == ["duration 197.0s outside 3-90s", "frame 1920x1080 is not 9:16"]


def test_missing_data_and_unverified_file_fail():
    result = check(None, job={}, title="", description="")
    assert not result["passed"]
    assert "missing video_checksum" in result["errors"]
    assert "video file not verified" in result["errors"]


def test_youtube_only_description_is_flagged_and_stale_size_fails():
    result = check(probe(mp4()), description="Xem https://youtube.com/@x #Shorts", actual_size=11)
    assert result["warnings"] == ["description has YouTube-only text (links, #Shorts, subscribe)"]
    assert result["errors"] == ["file size differs from the stored render (stale checksum)"]
