"""KIE (Knowledge Intelligence Engine): reviewed names in, sightings out."""

import json
import urllib.request


class KieClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 3.0):
        self.base_url, self.api_key, self.timeout = base_url.rstrip("/"), api_key, timeout

    def _call(self, path: str, body=None):
        request = urllib.request.Request(
            self.base_url + path, data=None if body is None else json.dumps(body).encode(),
            headers={"X-KIE-Key": self.api_key, "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.load(response)

    def reviewed_entities(self) -> list[dict]:
        return self._call("/v1/entities/reviewed")

    def observe_entities(self, records: list[dict]) -> None:
        self._call("/v1/entities/observations", {"source": "story-api", "records": records})
