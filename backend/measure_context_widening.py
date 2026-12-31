"""Prototype: decide a candidate name from a widening context, leave the rest for review. Read-only.

A candidate is looked at narrowly first (the name), then with one word beside it, then by its
surroundings alone. The first context whose labelled examples agree well enough decides.
Otherwise it goes to a review file; answers written there are learnt on the next run.

    python measure_context_widening.py --units units.json --gold ner-gold.json \\
        --unlabelled new-units.json --review review.jsonl

``--review`` holds article sentences: keep it outside the repository. Fill ``label`` with
PERSON, ORGANIZATION, LOCATION, CREDIT or NONE.
"""

import argparse
import html
import json
import os
import re
from collections import Counter, defaultdict

import measure_ner as m

_TOKEN = re.compile(r"\w+|[^\w\s]")
# narrow to wide; every key carries the proposed type and whether a longer candidate covers the name
LEVELS = (("name",), ("name+left", "name+right"), ("left2", "left", "right"), ("shape",))


def occurrences(article, forms):
    for unit in article["units"]:
        text = " ".join(html.unescape(unit["text"]).split())
        low = text.casefold()
        for form in sorted(forms, key=len, reverse=True):
            found = [x.span() for x in re.finditer(rf"(?<!\w){re.escape(form)}(?!\w)", low)]
            for start, end in found:
                yield text, start, end
            if found:
                break


def keys(text, start, end, kind, covered):
    name, before, after = text[start:end], _TOKEN.findall(text[:start]), _TOKEN.findall(text[end:])
    left = before[-1].casefold() if before else "^"
    right = after[0].casefold() if after else "$"
    left2 = " ".join(t.casefold() for t in before[-2:]) or "^"
    shape = ("upper" if name.isupper() else "title" if all(w[:1].isupper() for w in name.split()) else "mixed",
             min(len(name.split()), 4), left in ("^", ".", "!", "?", ":", "-", "–", "“", "\"", "("))
    low, base = name.casefold(), (kind, covered)
    return {"name": (low, *base), "name+left": (left, low, *base), "name+right": (low, right, *base),
            "left2": (left2, *base), "left": (left, *base), "right": (right, *base), "shape": (*shape, *base)}


def candidates(article, pool):
    """Every candidate of one article with its occurrences and their context keys."""
    spans = {}
    for kind, forms in pool:
        if kind in m.TYPES:
            spans[(kind, frozenset(forms))] = list(occurrences(article, forms))
    every = [(t, s, e) for found in spans.values() for t, s, e in found]
    result = []
    for (kind, forms), found in spans.items():
        rows = [keys(text, s, e, kind,
                     any(t == text and a <= s and e <= b and b - a > e - s for t, a, b in every))
                for text, s, e in found]
        result.append((kind, set(forms), found, rows))
    return result


def label_of(forms, gold, credits):
    for kind in m.TYPES:
        if forms & gold[kind]:
            return kind
    return "CREDIT" if forms & credits else "NONE"


def learn(examples):
    table = defaultdict(Counter)
    for row, label in examples:
        for level, key in row.items():
            table[(level, key)][label] += 1
    return table


def decide(row, table, support, purity):
    """``(label, level)`` from the narrowest context that is sure, else ``(None, None)``."""
    for level in LEVELS:
        best = None
        for name in level:
            counts = table.get((name, row[name]))
            if not counts:
                continue
            label, hits = counts.most_common(1)[0]
            total = sum(counts.values())
            if total >= support and hits / total >= purity and (best is None or hits > best[0]):
                best = (hits, label, name)
        if best:
            return best[1], best[2]
    return None, None


def run(rows, table, support, purity):
    """``rows`` of one article: the predicted names, the unsure ones, and how they were decided."""
    predicted, unsure, used = [], [], Counter()
    for kind, forms, found, occurrence_keys in rows:
        votes = [decide(row, table, support, purity) for row in occurrence_keys]
        labels = {label for label, _ in votes}
        if not found:  # another spelling than the article's: nothing to read, keep as proposed
            predicted.append((kind, forms))
            continue
        named = [(label, level) for label, level in votes if label in m.TYPES]
        if named:
            predicted.append((Counter(label for label, _ in named).most_common(1)[0][0], forms))
            used[named[0][1]] += 1
        elif None not in labels:
            used[votes[0][1]] += 1
        else:
            unsure.append((kind, forms, found[0]))
    return predicted, unsure, used


def main():
    args = argparse.ArgumentParser()
    for name in ("--units", "--gold", "--review", "--unlabelled"):
        args.add_argument(name, required=True)
    args = args.parse_args()
    units = json.load(open(args.units, encoding="utf-8"))
    labels = json.load(open(args.gold, encoding="utf-8"))["articles"]
    service, pipeline = m.extractor(), m.EntityPipeline()
    def read(article):
        current = m.article_level(service, article)
        pool = list(current)
        have = {(k, n) for k, forms in current for n in forms}
        pool += [(k, forms) for k, forms in m.mention_level(pipeline, article)
                 if not any((k, n) in have for n in forms)]
        return current, candidates(article, pool)

    data = []
    for article in units:
        entry = labels[article["article"]]
        gold = {t: {m.norm(n) for n in entry.get(t, [])} for t in m.TYPES}
        credits = {m.norm(n) for n in entry.get("CREDIT", [])}
        current, rows = read(article)
        data.append((article, rows, gold, credits, current))

    def examples(indexes):
        return [(row, label_of(forms, data[i][2], data[i][3]))
                for i in indexes for _, forms, _, rows in data[i][1] for row in rows]

    reviewed = []
    if os.path.exists(args.review):
        for line in open(args.review, encoding="utf-8"):
            entry = json.loads(line)
            if entry.get("label"):
                reviewed.append((keys(entry["sentence"], entry["start"], entry["end"], entry["type"],
                                      entry["covered"]), entry["label"]))
    dev = range(0, len(data), 2)
    test = range(1, len(data), 2)

    def evaluate(indexes, table_for, support, purity):
        total, final, unsure_all, used_all = Counter(), [], [], Counter()
        for i in indexes:
            article, rows, gold, credits, current = data[i]
            predicted, unsure, used = run(rows, table_for(i), support, purity)
            used_all.update(used)
            total["candidates"] += len(rows)
            total["unsure"] += len(unsure)
            # what is unsure stays as the current extractor has it
            current_names = {(k, n) for k, forms in current for n in forms}
            kept = [(k, forms) for k, forms, _ in unsure if any((k, n) in current_names for n in forms)]
            final.append(m.score(predicted + kept, gold, credits))
            for kind, forms in predicted:
                total["decided_names"] += 1
                total["decided_right"] += bool(forms & gold.get(kind, set()))
            unsure_all += [(article["article"], kind, forms, where) for kind, forms, where in unsure]
        return m.table(final)["ALL"], total, unsure_all, used_all

    # settings are chosen on the development half, each article judged by the other ones
    trials = []
    for support in (3, 5, 10):
        for purity in (0.9, 0.95, 1.0):
            cache = {}

            def others(i):
                cache.setdefault(i, learn(examples(j for j in dev if j != i) + reviewed))
                return cache[i]

            score, total, _, _ = evaluate(dev, others, support, purity)
            sure = total["decided_right"] / max(total["decided_names"], 1)
            trials.append((score["f1"], support, purity, total["unsure"] / total["candidates"], sure))
            print(f"dev support>={support} purity>={purity}: F1 {score['f1']}  unsure "
                  f"{100 * total['unsure'] / total['candidates']:.0f}%  decided right {100 * sure:.1f}%")
    # equal scores: take the setting that leaves less to review
    _, support, purity, _, _ = max(trials, key=lambda t: (t[0], -t[3]))
    table = learn(examples(dev) + reviewed)
    score, total, unsure, used = evaluate(test, lambda i: table, support, purity)
    baseline = m.table([m.score(data[i][4], data[i][2], data[i][3]) for i in test])["ALL"]
    print("\nchosen", support, purity, "| reviewed answers learnt", len(reviewed))
    print("test current ", baseline)
    print("test widening", score)
    print("test unsure", total["unsure"], "of", total["candidates"],
          "| decided names right", round(100 * total["decided_right"] / total["decided_names"], 1))
    print("decided at level", dict(used.most_common()))

    # Questions come from articles outside the labelled set: answers about the held-out half
    # would be learnt and then scored on the same articles.
    waiting = {}
    for article in json.load(open(args.unlabelled, encoding="utf-8")):
        rows = read(article)[1]
        for kind, forms, found, occurrence_keys in rows:
            if not found or any(decide(row, table, support, purity)[0] for row in occurrence_keys):
                continue
            text, start, end = found[0]
            entry = waiting.setdefault((kind, text[start:end]), {
                "type": kind, "name": text[start:end], "seen": 0, "article": article["article"], "sentence": text,
                "start": start, "end": end, "covered": occurrence_keys[0]["name"][-1], "label": ""})
            entry["seen"] += len(found)
    answered = []
    if os.path.exists(args.review):
        answered = [e for e in map(json.loads, open(args.review, encoding="utf-8")) if e.get("label")]
    known = {(e["type"], e["name"]) for e in answered}
    queue = sorted((e for k, e in waiting.items() if k not in known), key=lambda e: -e["seen"])
    with open(args.review, "w", encoding="utf-8") as handle:
        for entry in answered + queue:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print("review file", args.review, "| waiting", len(queue), "answered", len(answered),
          "| seen 3+ times", sum(e["seen"] >= 3 for e in queue))


if __name__ == "__main__":
    main()
