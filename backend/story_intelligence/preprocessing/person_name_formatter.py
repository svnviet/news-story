import re

from story_intelligence.domain.source_item import EntitySet


class PersonNameFormatter:
    """Render a person with a source-backed Vietnamese form of address."""

    HO_CHI_MINH = re.compile(r"^h[ồo]\s+ch[ií]\s+minh$", re.IGNORECASE)

    def format(self, name: str, entities: EntitySet) -> str:
        clean_name = re.sub(r"\s+", " ", name).strip()
        if self.HO_CHI_MINH.match(clean_name):
            return f"Bác {clean_name}"
        honorific = entities.person_honorifics.get(clean_name.casefold())
        return f"{honorific} {clean_name}" if honorific else clean_name
