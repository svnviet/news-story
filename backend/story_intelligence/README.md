# Story Intelligence MVP

Rule-based intelligence pipelines include the legacy RSS clustering flow and the
typed evidence → entity → grounded fact → relationship → `StoryPlan` flow. The
typed `story_intelligence` service ends at `StoryPlan`; it does not own Writer,
LLM, TTS, video or publishing behavior.

Downstream narration and provider selection are outside this package and outside
the current implementation scope.

Kiến trúc Intelligence mở rộng, data contracts và roadmap triển khai được mô tả
tại [`docs/intelligence`](../docs/intelligence/README.md).

## Setup

```bash
pip install -r requirements.txt
python -m story_intelligence.setup_indexes
pytest story_intelligence/tests
```

Use the existing database client:

```python
from settings.db import client
from story_intelligence import StoryPipeline

result = await StoryPipeline(client["vn-news"]).process_new_item(source_item_id)
```

For FastAPI, include `story_intelligence.api.create_router(pipeline)` in an application. The existing website is Flask, so this module deliberately does not alter `app.py`.

The MVP extracts facts from titles and RSS summaries only. Vietnamese entity recognition and structured rewriting are deterministic heuristics; editorial review remains necessary for ambiguous language, aliases, and nuanced contradictions.

## Structured fact boundary

```python
from story_intelligence.story_assembly import assemble_story

story_plan = assemble_story(grounded_facts, fact_relationships)
```

The entry point is deterministic and side-effect free: no database, network,
current-time, Writer or TTS dependency. It selects safely grounded facts and
preserves evidence, provenance, uncertainty, exclusions and contradictions for a
later LLM. Contract details are documented in
[`docs/intelligence/story-assembly.md`](../docs/intelligence/story-assembly.md).

Sample data for three events across `vnexpress`, `nld`, and `tuoitre` is in `tests/fixtures/source_items_seed.json` and can be loaded with `mongoimport --jsonArray` after choosing the target database explicitly.
