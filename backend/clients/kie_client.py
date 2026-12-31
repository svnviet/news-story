"""KIE (Knowledge Intelligence Engine): reviewed names in, sightings out."""

import json
import urllib.request


class KieClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 3.0):
        self.base_url, self.api_key, self.timeout = base_url.rstrip("/"), api_key, timeout

    def _call(self, path: str, body=None):
        request = urllib.request.Request(
            self.base_url + path, data=None if body is None else json.dumps(body).encode(),
            headers={"X-API-Key": self.api_key, "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.load(response)

    def reviewed_entities(self) -> list[dict]:
        return self._call("/v1/entities/reviewed")

    def decide_batch(self, items: list[dict]) -> list[dict]:
        return self._call("/v1/entity-rules/batch", {"items": items})

    def save_mentions(self, document: str, pipeline_version: str, mentions: list[dict]) -> None:
        self._call("/v1/mentions", {"document": document, "pipeline_version": pipeline_version,
                                    "mentions": mentions[:2000]})

    def save_assertions(self, document: str, pipeline_version: str, assertions: list[dict]) -> None:
        self._call("/v1/assertions", {"document": document, "pipeline_version": pipeline_version,
                                      "assertions": assertions[:500]})

    def mention_patterns(self) -> list[dict]:
        return self._call("/v1/mention-patterns?status=active")

    def words(self) -> list[dict]:
        return self._call("/v1/words")

    def common_names(self, seen: int) -> list[str]:
        return self._call(f"/v1/entities/common?seen={int(seen)}")

    def observe_entities(self, records: list[dict]) -> None:
        self._call("/v1/entities/observations", {"source": "story-api", "records": records})
