"""Grade what story-api published against KIE's knowledge.

Each entity is confirmed, rejected, truncated (the start of a longer known name
that the text actually says), or unverified. Recall uses only the reference list,
which does not come from story-api."""

import re

BOILERPLATE = re.compile(r"(^\s*(VOV\.VN|VTV\.vn|VHO|\(Chinhphu\.vn\))\s*[-–]|Your browser does not support|"
                         r"\(Ảnh:|^\s*Ảnh:|Ảnh minh h[ọo]a|Đăng ký nhận tin)", re.I)
TYPE_BY_FIELD = {"people": "PERSON", "organizations": "ORGANIZATION", "locations": "LOCATION"}


def _says(text: str, name: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


class Checker:
    def __init__(self, entities: list[dict], reference: list[tuple[str, str, str]]):
        self.status = {(e["type"], e["name"]): e["status"] for e in entities}
        self.reference = {(kind, name): canonical for name, kind, canonical in reference}
        known = {key for key, status in self.status.items() if status == "approved"} | set(self.reference)
        self.by_first: dict = {}
        for kind, name in known:
            self.by_first.setdefault((kind, name.split()[0]), []).append(name)

    def entity(self, kind: str, name: str, text: str) -> str:
        if (kind, name) in self.reference or self.status.get((kind, name)) == "approved":
            return "confirmed"
        for longer in self.by_first.get((kind, (name.split() or [""])[0]), []):
            if longer.startswith(name) and len(longer) > len(name) and _says(text, longer):
                return "truncated"
        return "rejected" if self.status.get((kind, name)) == "rejected" else "unverified"

    def run(self, documents: list[dict]) -> dict:
        kinds = dict.fromkeys(TYPE_BY_FIELD.values())
        tally = {k: dict.fromkeys(("confirmed", "rejected", "truncated", "unverified"), 0) for k in kinds}
        recall = {"LOCATION": [0, 0], "ORGANIZATION": [0, 0]}
        facts = {"total": 0, "no_entity": 0, "boilerplate": 0, "fragment": 0, "duplicate": 0}
        examples: dict = {}
        for document in documents:
            texts = [document["title"], *[f.get("text") or "" for f in document.get("facts") or []]]
            text = "\n".join(texts)
            found = {(TYPE_BY_FIELD[field], name) for field, names in (document.get("entities") or {}).items()
                     if field in TYPE_BY_FIELD for name in names or []}
            for kind, name in found:
                grade = self.entity(kind, name, text)
                tally[kind][grade] += 1
                if grade in ("rejected", "truncated"):
                    examples.setdefault(f"{grade} {kind}: {name}", [0, document["cluster_id"]])[0] += 1
            # every reference name the text says should be among the cluster's entities
            said = {(kind, c) for (kind, name), c in self.reference.items() if _says(text, name)}
            have = {(kind, self.reference.get((kind, name), name)) for kind, name in found}
            for kind, canonical in said:
                recall[kind][0] += (kind, canonical) in have
                recall[kind][1] += 1
            seen = set()
            for fact in document.get("facts") or []:
                sentence = fact.get("text") or ""
                facts["total"] += 1
                facts["no_entity"] += not fact.get("entities")
                facts["boilerplate"] += bool(BOILERPLATE.search(sentence))
                facts["fragment"] += len(sentence.split()) < 8
                facts["duplicate"] += sentence.casefold() in seen
                seen.add(sentence.casefold())
        return {
            "clusters": len(documents), "entities": tally,
            "reference_recall": {k: {"found": a, "said": b, "recall": round(a / b, 3) if b else None}
                                 for k, (a, b) in recall.items()},
            "facts": facts,
            "top_errors": [{"error": k, "clusters": v[0], "example_cluster": v[1]}
                           for k, v in sorted(examples.items(), key=lambda i: -i[1][0])[:25]],
        }
