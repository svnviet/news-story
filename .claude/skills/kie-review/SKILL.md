---
name: kie-review
description: Review KIE from a Claude session through the Learning Engine - label queued entities and phrases, read facts and tag the names in them, harvest what story-api's NER classified. Use when asked to review, label or clean up KIE, or to improve NER from facts.
---

# KIE review

Run on the machine hosting news-story; `kie-engine` and `learning-engine` must be active.
Everything goes through `LearningEngine/review_cli.py` (labels are recorded as `MODEL`).

**Verdicts reach production**: story-api reads approved and rejected names from KIE every ten minutes.
Label only what the examples make clear; use `UNCERTAIN` otherwise. A person's label and the reference
list cannot be overruled.

## Steps

1. Harvest names story-api already classified (safe to repeat; adds unreviewed candidates only):
   `cd KIEEngine && set -a && . ./.env && set +a && .venv/bin/python -m kie.pipeline.build harvest`
2. `./review_cli.py queue --limit 60` - rows are `[name, type, count, example]`.
   Write `decisions.json`: `{"kind":"entity","key":name,"type":type,"judgment":"TRUE|FALSE|UNCERTAIN"}`,
   with `"canonical"` for an alias. Then `./review_cli.py label decisions.json`.
   - FALSE: a cut name ("Viện Nghiên"), a common word, or the wrong type ("Vietcombank" as PERSON).
     A rejection is per name and type.
   - TRUE: a complete proper name of that type.
3. `./review_cli.py facts --limit 30` - facts in which the extractor found no name.
   For **each** fact list every person, organization and location written in it (an empty list is
   a valid answer), names exactly as written. `./review_cli.py annotate facts.json`.
4. `./review_cli.py compare` and report the figures against the previous run, with how many were
   labelled, and any `kept_earlier_verdict` (a disagreement to show the user).

Phrases: `queue --kind phrase`, same label file with `"kind":"phrase"` and no type.
Never put article text into commits or logs.
