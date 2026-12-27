"""Resolve location mentions to stable geographic identifiers."""

import json
import re
import unicodedata
from pathlib import Path

import pycountry


def normalize_geo_name(value: str) -> str:
    value = unicodedata.normalize("NFC", value).casefold().strip()
    value = re.sub(r"[^\wÀ-ỹ]+", " ", value, flags=re.UNICODE)
    return re.sub(r"\s+", " ", value).strip()


class GeoResolver:
    """Local-first resolver using project aliases and ISO 3166 (pycountry)."""

    def __init__(self, db=None, aliases_path: Path | None = None):
        self.collection = db.geo_entities if db is not None else None
        path = aliases_path or Path(__file__).with_name("data") / "geo_aliases.json"
        with path.open(encoding="utf-8") as source:
            records = json.load(source)
        self.alias_index: dict[str, dict] = {}
        for record in records:
            self._index_record(record, "project_aliases")
        self._load_iso_countries()
        if self.collection is not None:
            self.collection.create_index("geo_id", unique=True)
            self.collection.create_index("aliases_normalized")
        self._alias_pattern = self._compile_alias_pattern()

    def _compile_alias_pattern(self) -> re.Pattern | None:
        # find_mentions used to re.search() every alias individually (250+
        # ISO country aliases alone) against each call's text -- one combined
        # alternation, compiled once here instead of per find_mentions() call,
        # measured ~50ms/headline faster on a 50-headline benchmark corpus.
        matchable = sorted(
            (
                alias
                for alias, record in self.alias_index.items()
                if record["source"] == "project_aliases" or len(alias) >= 3
            ),
            key=len,
            reverse=True,
        )
        if not matchable:
            return None
        return re.compile(
            rf"(?<!\w)(?:{'|'.join(re.escape(alias) for alias in matchable)})(?!\w)"
        )

    def _load_iso_countries(self):
        for country in pycountry.countries:
            code = country.alpha_2
            # No ISO letter codes: matching ignores case, so "NAM", "SAU", "COM"
            # or "CAN" turned ordinary Vietnamese words into countries. A code
            # the news really uses belongs in geo_aliases.json.
            aliases = [country.name]
            for attribute in ("official_name", "common_name"):
                value = getattr(country, attribute, None)
                if value:
                    aliases.append(value)
            record = {
                "geo_id": f"country:{code}",
                "canonical_name": country.name,
                "type": "COUNTRY",
                "country_code": code,
                "aliases": aliases,
            }
            self._index_record(record, "iso3166", overwrite=False)

    def _index_record(self, record: dict, source: str, overwrite=True):
        indexed = {**record, "source": source}
        indexed["aliases_normalized"] = sorted(
            {normalize_geo_name(value) for value in record["aliases"]}
        )
        for alias in indexed["aliases_normalized"]:
            if overwrite or alias not in self.alias_index:
                self.alias_index[alias] = indexed

    def find_mentions(self, text: str, detected: list[str] | None = None) -> list[dict]:
        normalized_text = normalize_geo_name(text)
        candidates = list(detected or [])
        # Short aliases (for example "Mỹ") are allowed from the curated file;
        # ISO aliases must be at least three characters to avoid prose collisions
        # -- see _compile_alias_pattern for where that split is applied.
        if self._alias_pattern is not None:
            candidates.extend(
                match.group() for match in self._alias_pattern.finditer(normalized_text)
            )
        matches: dict[str, list[tuple[str, dict]]] = {}
        for value in candidates:
            resolved = self.resolve(value)
            if resolved:
                matches.setdefault(resolved["geo_id"], []).append((value, resolved))
        return [self._merge_geo_matches(matches[geo_id]) for geo_id in sorted(matches)]

    @staticmethod
    def _merge_geo_matches(matches: list[tuple[str, dict]]) -> dict:
        """Merge alias evidence while selecting canonical display metadata explicitly.

        Source priority applies only to canonical display fields. Every detected
        surface and provider remains available to downstream mention generation.
        """

        source_priority = {
            "project_aliases": 0,
            "database": 1,
            "iso3166": 2,
            "vietnamese_location_ner": 3,
        }

        def canonical_key(item):
            value, resolved = item
            return (
                source_priority.get(resolved.get("source"), 99),
                normalize_geo_name(resolved.get("canonical_name") or ""),
                normalize_geo_name(value),
                value,
            )

        preferred_value, preferred = min(matches, key=canonical_key)
        matched_by_key: dict[tuple[str, str], str] = {}
        provenance_by_key: dict[tuple[str, str], dict] = {}
        aliases_by_key: dict[tuple[str, str], str] = {}
        for value, resolved in matches:
            normalized = normalize_geo_name(value)
            matched_by_key[(normalized, value)] = value
            provenance_by_key[(normalized, resolved.get("source") or "")] = {
                "alias": value,
                "normalized_alias": normalized,
                "source": resolved.get("source"),
            }
            alias_values = [
                resolved.get("canonical_name"),
                resolved.get("matched_alias"),
                *resolved.get("aliases", []),
            ]
            for alias in filter(None, alias_values):
                aliases_by_key[(normalize_geo_name(alias), alias)] = alias

        matched_aliases = [matched_by_key[key] for key in sorted(matched_by_key)]
        alias_provenance = [provenance_by_key[key] for key in sorted(provenance_by_key)]
        aliases = [aliases_by_key[key] for key in sorted(aliases_by_key)]
        return {
            **preferred,
            "matched_alias": preferred_value,
            "matched_aliases": matched_aliases,
            "alias_provenance": alias_provenance,
            "aliases": aliases,
            "aliases_normalized": sorted(
                {normalize_geo_name(alias) for alias in aliases}
            ),
        }

    def resolve(self, value: str) -> dict | None:
        normalized = normalize_geo_name(value)
        record = self.alias_index.get(normalized)
        if record is None and self.collection is not None:
            record = self.collection.find_one(
                {"aliases_normalized": normalized}, {"_id": 0}
            )
        if record is None:
            # Preserve recognized Vietnamese administrative locations even when
            # no authoritative admin code has been loaded yet.
            if value.strip():
                return {
                    "geo_id": f"place:{self._slug(value)}",
                    "canonical_name": value.strip(),
                    "type": "PLACE",
                    "country_code": "VN",
                    "matched_alias": value,
                    "source": "vietnamese_location_ner",
                    "aliases": [value.strip()],
                    "aliases_normalized": [normalized],
                }
            return None
        return {
            **{
                key: record.get(key)
                for key in (
                    "geo_id",
                    "canonical_name",
                    "type",
                    "country_code",
                    "source",
                )
            },
            "matched_alias": value,
            "aliases": record.get("aliases", []),
            "aliases_normalized": record.get("aliases_normalized", []),
        }

    def persist(self, locations: list[dict]):
        if self.collection is None:
            return
        for location in locations:
            document = {
                key: value for key, value in location.items() if key != "matched_alias"
            }
            self.collection.update_one(
                {"geo_id": location["geo_id"]}, {"$set": document}, upsert=True
            )

    @staticmethod
    def _slug(value: str) -> str:
        ascii_value = "".join(
            character
            for character in unicodedata.normalize("NFD", value.casefold())
            if unicodedata.category(character) != "Mn"
        ).replace("đ", "d")
        return re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")
