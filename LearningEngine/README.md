# LearningEngine

Detects, selects, evaluates, improves. It reads the queue from KIE, lets a person label, keeps every label,
and compares story-api's output with what is known, run after run.

```
story-api ──export──> KIE <──API── LearningEngine <── person (web page)
    ^                                   |
    └──── feedback file, applied by hand ┘
```

| | |
|---|---|
| Web page | `http://127.0.0.1:8020/` — uncertain mentions, patterns, entities, phrases, comparison, history |
| Database | `learning` on the `kie-postgres` server: `labels`, `comparisons` |
| Needs | KIE running; `.env`: `LEARNING_API_KEY`, `LEARNING_DATABASE_URL`, `KIE_URL`, `KIE_API_KEY` |

## Uncertain mentions

KIE queues the mentions the extractor was not sure of. A person answers them on the web page, a model
session with `review_cli.py mentions` / `answer`; each answer says who gave it, and a model never replaces
a person's. `review_cli.py patterns` (or the button on the page) proposes the words that decided two or
more different names ("Trường THPT", "Ảnh:") as candidate patterns. A candidate does nothing until a
person turns it on, and KIE refuses one without enough proof.

`review_cli.py errors` (tab "Nhóm lỗi") groups the answers that differ from the prediction, with counts and
whether they are still wrong. `review_cli.py regression out.jsonl` exports every judged answer with what is
predicted now: re-run extraction, export again, compare. The file holds words from articles, so it must be
outside the repository.

A label goes to KIE as a human judgment (it outranks any model) and is recorded here.
`GET /api/feedback` returns the entity labels in the form `backend/entity_vocab.py review-apply` reads;
applying them changes production and is a separate, deliberate step.

```
cd LearningEngine
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m pytest tests          # uses the learning_test database
```

Not done: model training, automatic sampling policy, OBS reporting.
