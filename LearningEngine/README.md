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
| Web page | `http://127.0.0.1:8020/` — entities, phrases, comparison, history |
| Database | `learning` on the `kie-postgres` server: `labels`, `comparisons` |
| Needs | KIE running; `.env`: `LEARNING_API_KEY`, `LEARNING_DATABASE_URL`, `KIE_URL`, `KIE_API_KEY` |

A label goes to KIE as a human judgment (it outranks any model) and is recorded here.
`GET /api/feedback` returns the entity labels in the form `backend/entity_vocab.py review-apply` reads;
applying them changes production and is a separate, deliberate step.

```
cd LearningEngine
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m pytest tests          # uses the learning_test database
```

Not done: model training, automatic sampling policy, OBS reporting.
