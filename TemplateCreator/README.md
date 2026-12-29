# TemplateCreator

Turns a reference video into a script template for story-api. Nothing is added without a review.

```
upload video ─> measure (size, length, speech) ─> Claude describes the hook and the structure
             ─> draft YAML ─> a person edits and approves ─> backend/pipeline/scripting/templates/<id>.yaml
```

| | |
|---|---|
| Web page | `http://127.0.0.1:8030/` |
| `.env` | `TEMPLATE_CREATOR_API_KEY` (the page asks for it), `ANTHROPIC_API_KEY` or `ant auth login`, `WHISPER_MODEL` |
| Data | `data/<job>/`: the video and `job.json` |

```
cd TemplateCreator
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m pytest tests
.venv/bin/uvicorn creator.app:create_app --factory --env-file .env --host 127.0.0.1 --port 8030
```

- Only the transcript and measurements are sent to the Claude API. The video file itself stays on this machine.
- Speech is read on this machine by faster-whisper; the first video with sound downloads the model.
- Without Claude credentials the draft is built from measurements only.
- An added template is visible to story-api at once. `use_for` makes `template_id: auto` pick it; a `use_for`
  that overlaps another template's is refused.
- A template changes sentence counts, length and instructions. No images are read,
  and it cannot add new section types.

Not done: a systemd unit, OBS reporting.
