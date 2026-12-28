# KIEEngine — Knowledge Intelligence Engine

Acquires, organises, maintains and retrieves the linguistic and domain knowledge of the NLP ecosystem.
NLP Processing understands text, KIE knows and supplies knowledge, the Learning Engine finds gaps and
measures. KIE does not run NER, classification or relation extraction.

```
NLP Processing Engine  <-- knowledge / candidates -->  KIE  <-- verdicts, evaluation -->  Learning Engine
```

## Modules

| Module | Code | Stored in | State |
|---|---|---|---|
| Vocabulary | `services/vocabulary.py` | `phrases`, `phrase_variants`, `phrase_contexts`, `phrase_concepts` | phrases, spellings, sightings, meanings; empty until filled |
| Context | `services/context.py` | `context_*` | rules and reviewed cases, imported from the news pipeline |
| Semantic | `services/semantic.py` | - | embeddings on demand, off without a model; no vector store or clustering yet |
| Entity | `services/entity.py` | `entities` | resolve, aliases, candidates with context |
| Knowledge | `services/knowledge.py` | `concepts`, `knowledge_nodes`, `knowledge_node_closure`, `concept_relations` | concepts, tree of any depth, evidenced relations; empty until filled |
| Retrieval | `services/retrieval.py` | - | approved terms and names found in a text |

Layering: `api/ -> services/ -> repositories/`.

## Database

The engine has its own PostgreSQL (16, with pgvector) in the `kie-postgres` container, reachable only on
`127.0.0.1:5440`. The schema is `kie/schema.sql`, applied at start-up.

```
cd KIEEngine            # .env: KIE_POSTGRES_PASSWORD, KIE_DATABASE_URL, KIE_API_KEY
docker compose up -d
```

`python -m kie.import_mongo` (with `KIE_SOURCE_MONGO_URI`) copies the news pipeline's entity dictionary and
context rules into KIE. It only reads MongoDB and can be repeated. Until `backend` calls KIE, MongoDB stays
the source the pipeline uses: review there, then import again.

## Run

```
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
set -a; . ./.env; set +a
.venv/bin/uvicorn kie.api.app:create_app --factory --host 127.0.0.1 --port 8010
.venv/bin/python -m pytest tests     # uses the kie_test database
```

| Method and path | Purpose |
|---|---|
| `POST /v1/retrieve` | knowledge that concerns a text |
| `POST /v1/entities/resolve` | known name, or keep it as a candidate |
| `GET /v1/vocabulary?q=`, `GET /v1/vocabulary/{phrase}` | spelling search, look up |
| `POST /v1/vocabulary`, `/observe`, `/express` | propose a phrase, record a sighting, link a meaning |
| `POST /v1/concepts` | propose a concept |
| `POST /v1/tree/nodes`, `PUT .../{id}/parent`, `GET .../{id}/subtree` and `/ancestors` | knowledge tree |
| `GET /v1/context/{word}` | rules and examples of an ambiguous word |
| `POST /v1/semantic/embed` | vectors |
| `GET`/`POST /v1/knowledge/...` | relations between concepts |

## Design

Phase 1 (core knowledge) of the hierarchical semantic knowledge base: a **phrase** is what is written, a
**concept** is a meaning, a **context** is a sentence where the phrase occurred, a **node** places knowledge
in a tree. One phrase may express several concepts. The database keeps the closure table and refuses cycles.
At most 50 unassigned sentences are kept per phrase; every sighting is counted.

Later phases: phrase relations and hybrid search (2); claims, judgments and evidence (3); profiling and
analysis priority (4); change proposals and releases (5).

## Not done yet

- Knowledge versions: publishing and rolling back a release, gated on the Learning Engine's evaluation.
- Review and approval endpoints (entity review still uses `backend/entity_vocab.py`).
- Observability through `svn-obskit`, required before this runs as a service.
- `backend` does not call KIE yet. Candidates KIE records are not reviewed by `/entity-review`.
- Embeddings are not stored; pgvector is enabled for it.

## Running here

| | |
|---|---|
| Services | systemd --user `kie-engine` (:8010), `learning-engine` (:8020); copies in `deploy/` |
| Refresh | `kie-refresh.timer`, 02:30 daily: sync, fill, profile, evaluate, then the Learning Engine comparison |
| Run now | `systemctl --user start kie-refresh` |
| After a Windows restart | `deploy/wsl-keep-running.vbs` in the Startup folder starts WSL at logon |
| story-api | reads verdicts and writes sightings only when `KIE_URL` and `KIE_API_KEY` are in `backend/.env` |
| OBS | services `kie-engine`, `learning-engine`; workflow `kie-refresh` |

Also: `pipeline.build fill | export | annotate | profile | evaluate`, `/v1/review/*`, `/v1/entities/reviewed`,
`/v1/entities/observations`, `/v1/evaluation/story-api`.

Limits: the refresh mines every stored cluster, so it slows as they accumulate. Concept relations, evidence
and change proposals are not filled.
