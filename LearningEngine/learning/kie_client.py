"""The only way this engine reaches KIE: its HTTP API."""

import json
import urllib.error
import urllib.parse
import urllib.request


class KieError(RuntimeError):
    pass


class KieClient:
    def __init__(self, base_url: str, key: str, timeout: int = 600):
        self.base_url, self.key, self.timeout = base_url.rstrip("/"), key, timeout

    def _call(self, method: str, path: str, body=None):
        request = urllib.request.Request(
            self.base_url + path, method=method, data=None if body is None else json.dumps(body).encode(),
            headers={"X-KIE-Key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise KieError(f"KIE answered {exc.code}: {exc.read()[:200].decode(errors='replace')}") from exc
        except urllib.error.URLError as exc:
            raise KieError("KIE is not reachable") from exc

    def queue(self, kind, status, limit, query, fresh=False):
        params = urllib.parse.urlencode({"kind": kind, "status": status, "limit": limit, "q": query,
                                         "fresh": str(fresh).lower()})
        return self._call("GET", f"/v1/review/queue?{params}")

    def label(self, body: dict):
        return self._call("POST", "/v1/review/label", body)

    def facts(self, limit, unnamed):
        return self._call("GET", f"/v1/review/facts?limit={int(limit)}&unnamed={str(unnamed).lower()}")

    def annotate_fact(self, body: dict):
        return self._call("POST", "/v1/review/facts", body)

    def grade_story_api(self):
        return self._call("POST", "/v1/evaluation/story-api")
