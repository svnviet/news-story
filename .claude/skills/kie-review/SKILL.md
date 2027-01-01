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

## A wrong-looking name: keep reading until one occurrence is right

A `FALSE` label rejects the name everywhere, and no context rule can bring it back. So before giving it,
judge the occurrences one by one, not only the queue example. From `KIEEngine`:

    .venv/bin/python ~/.claude/skills/kie-review/occurrences.py show "Trần Mai" 30

- An occurrence inside a longer name ("Trần Mai Ngọc" for "Trần Mai") is **not** an occurrence of this
  name: it counts neither way.
- The search reads cluster facts and the stored examples, not whole articles, so photo captions are
  mostly missing: finding nothing right is not proof that nothing is.
- **Stop at the first `TRUE` occurrence.** Do not reject the name: label it `UNCERTAIN` (or `TRUE` if the
  other uses are rare noise), and add a rule for the wrong context only.
- **All occurrences shown are wrong:** label `FALSE`. Say how many were read.
- **Only one occurrence found** and it could be a real name: `UNCERTAIN`.
- Cut names, titles and common words still get the check; it is quick when every occurrence reads the same.

Adding a rule (neighbour words, lowercase):

    occurrences.py rule "Trần Mai" PERSON FALSE "ảnh" "" "photo credit"

Then check it with `decide` on the wrong sentence **and** on the `TRUE` sentence: it must reject the first
and leave the second. The reader ignores punctuation, so "ảnh" also matches "hình ảnh Trần Mai"; if the
neighbour words cannot separate the two, add no rule, leave `UNCERTAIN` and note the case for the user
(`docs/error-case-design.md`).

Photo credits ("Ảnh: ...") name the photographer, not someone in the story: the user wants them dropped
in that context only.

## Steps

1. Harvest names story-api already classified (safe to repeat; adds unreviewed candidates only):
   `cd KIEEngine && set -a && . ./.env && set +a && .venv/bin/python -m kie.pipeline.build harvest`
2. `./review_cli.py queue --limit 60` - rows are `[name, type, count, example]`.
   Write `decisions.json`: `{"kind":"entity","key":name,"type":type,"judgment":"TRUE|FALSE|UNCERTAIN"}`,
   with `"canonical"` for an alias. Then `./review_cli.py label decisions.json`.
   - FALSE: a cut name ("Viện Nghiên"), a common word, or the wrong type ("Vietcombank" as PERSON),
     after the occurrence check above. A rejection is per name and type.
   - TRUE: a complete proper name of that type.
3. `./review_cli.py facts --limit 30` - facts in which the extractor found no name.
   For **each** fact list every person, organization and location written in it (an empty list is
   a valid answer), names exactly as written. `./review_cli.py annotate facts.json`.
4. `./review_cli.py compare` and report the figures against the previous run, with how many were
   labelled, and any `kept_earlier_verdict` (a disagreement to show the user).

Phrases: `queue --kind phrase`, same label file with `"kind":"phrase"` and no type.
Never put article text into commits or logs.
