import io

import av
import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image

from creator import media, templates
from creator.analyzer import AnalyzerError
from creator.app import create_app
from creator.service import TemplateService

MEASURES = {"duration_seconds": 45.0, "width": 1080, "height": 1920, "transcript": []}
ANALYSIS = {"template_id": "gia-vang-nhanh", "name": "Giá vàng nhanh", "news_type": "giá vàng",
            "category": "kinh-doanh", "article_type": "breaking_news", "hook": [
                {"start_seconds": 0, "end_seconds": 3, "technique": "câu hỏi", "sentence_pattern": "Vì sao {X}?"}], "sections": [
                {"role": "hook", "start_seconds": 0, "end_seconds": 3, "instruction": "Nêu giá."},
                {"role": "key_details", "start_seconds": 3, "end_seconds": 40, "instruction": "Chi tiết."}]}


class FakeAnalyzer:
    def __init__(self, result=ANALYSIS):
        self.result = result

    def analyse(self, measures, categories):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def template_dir(tmp_path):
    folder = tmp_path / "templates"
    folder.mkdir()
    (folder / "short-news-45s.yaml").write_text("use_for: {max_facts: 29}\n", encoding="utf-8")
    return folder


def client(tmp_path, template_dir, analyzer):
    service = TemplateService(tmp_path / "data", template_dir, analyzer, lambda path: MEASURES)
    return TestClient(create_app(service, "k"), headers={"X-Creator-Key": "k"})


def upload(api):
    return api.post("/api/jobs", files={"video": ("a.mp4", io.BytesIO(b"x"), "video/mp4")}).json()["id"]


def test_upload_review_then_add(tmp_path, template_dir):
    api = client(tmp_path, template_dir, FakeAnalyzer())
    job_id = upload(api)
    job = api.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "review"
    assert not (template_dir / "gia-vang-nhanh.yaml").exists()  # nothing is added before the review

    assert api.post(f"/api/jobs/{job_id}/add", json={"yaml": job["draft"]}).json()["status"] == "added"
    added = yaml.safe_load((template_dir / "gia-vang-nhanh.yaml").read_text(encoding="utf-8"))
    assert added["use_for"] == {"categories": ["kinh-doanh"], "max_facts": 29}
    assert "duration" not in added and added["unbounded_facts"] is True
    assert not any("max_items" in s for s in added["sections"].values())
    assert api.post(f"/api/jobs/{job_id}/add", json={"yaml": job["draft"]}).status_code == 409


def test_without_claude_there_is_still_a_draft(tmp_path, template_dir):
    api = client(tmp_path, template_dir, FakeAnalyzer(AnalyzerError("no key")))
    job = api.get(f"/api/jobs/{upload(api)}").json()
    assert job["analysis_error"] == "no key"
    templates.check(job["draft"], template_dir)


def test_existing_and_clashing_templates_are_refused(tmp_path, template_dir):
    text = templates.draft(MEASURES, {**ANALYSIS, "category": None})
    templates.add(text, template_dir)
    with pytest.raises(templates.TemplateError, match="đã tồn tại"):
        templates.add(text, template_dir)
    clash = text.replace("gia-vang-nhanh", "another") + "use_for: {max_facts: 10}\n"
    with pytest.raises(templates.TemplateError, match="trùng"):
        templates.check(clash, template_dir)
    with pytest.raises(templates.TemplateError, match="template_id"):
        templates.check(text.replace("gia-vang-nhanh", "../x"), template_dir)


def test_wrong_key_is_refused(tmp_path, template_dir):
    api = client(tmp_path, template_dir, FakeAnalyzer())
    assert api.get("/api/jobs", headers={"X-Creator-Key": "no"}).status_code == 401


def test_a_real_video_is_measured(tmp_path):
    path = tmp_path / "clip.mp4"
    with av.open(str(path), "w") as container:
        stream = container.add_stream("mpeg4", rate=10)
        stream.width, stream.height, stream.pix_fmt = 180, 320, "yuv420p"
        for index in range(40):
            image = Image.new("RGB", (180, 320), "black" if index < 20 else "white")
            container.mux(stream.encode(av.VideoFrame.from_image(image)))
        container.mux(stream.encode())
    measures = media.analyse(path)
    assert (measures["width"], measures["transcript"]) == (180, [])
    assert 3.5 < measures["duration_seconds"] < 4.5


def test_speech_decoding_accepts_the_installed_av(tmp_path):
    from faster_whisper.audio import decode_audio

    path = tmp_path / "tone.wav"
    with av.open(str(path), "w") as container:
        stream = container.add_stream("pcm_s16le", rate=16000, layout="mono")
        frame = av.AudioFrame(format="s16", layout="mono", samples=1600)
        frame.planes[0].update(bytes(frame.planes[0].buffer_size))
        frame.sample_rate = 16000
        container.mux(stream.encode(frame))
        container.mux(stream.encode())
    assert len(decode_audio(str(path))) == 1600
