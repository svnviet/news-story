"""4. Entity Intelligence: registry, aliases, resolution."""

from .text import normalize

TYPES = ("PERSON", "ORGANIZATION", "LOCATION")


class EntityService:
    def __init__(self, repository):
        self.repository = repository

    def common_names(self, seen: int) -> list[str]:
        return self.repository.common(seen)

    def reviewed(self) -> list[dict]:
        return self.repository.reviewed()

    def observe(self, records: list[dict], source: str) -> int:
        """Count what a processor met. A verdict already given is never changed."""
        stored = 0
        for record in records:
            name = normalize(record.get("name") or "")
            if record.get("type") in TYPES and name and len(name) <= 120:
                self.repository.observe(name, record["type"], max(1, int(record.get("seen") or 1)),
                                        [str(x)[:300] for x in record.get("examples") or []][-3:], source)
                stored += 1
        return stored

    def resolve(self, name: str, kind: str, context: str = "", source: str = "nlp") -> dict:
        """The registry's answer for a name. An unknown name is kept with its
        context as a candidate for review."""
        if kind not in TYPES:
            raise ValueError(f"unknown entity type: {kind}")
        name = normalize(name)
        if not name or len(name) > 120:
            raise ValueError("name must have 1 to 120 characters")
        found = self.repository.get(name, kind)
        status = found[0].get("status") if found else None
        if status == "approved":
            canonical = found[0].get("canonical") or name
            return {"status": "known", "name": name, "type": kind, "canonical": canonical,
                    "aliases": self.repository.aliases(canonical, kind)}
        if status == "rejected":
            return {"status": "rejected", "name": name, "type": kind}
        self.repository.add_candidate(name, kind, normalize(context), source)
        return {"status": "candidate", "name": name, "type": kind}
