"""The only way this engine reaches KIE: its HTTP API."""

import json
import urllib.error
import urllib.parse
import urllib.request


class KieError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class KieClient:
    def __init__(self, base_url: str, key: str, timeout: int = 600):
        self.base_url, self.key, self.timeout = base_url.rstrip("/"), key, timeout

    def _call(self, method: str, path: str, body=None):
        request = urllib.request.Request(
            self.base_url + path, method=method, data=None if body is None else json.dumps(body).encode(),
            headers={"X-API-Key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise KieError(f"KIE answered {exc.code}: {exc.read()[:200].decode(errors='replace')}", exc.code) from exc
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

    def mention_queue(self, reviewer_type, limit):
        params = urllib.parse.urlencode({"reviewer_type": reviewer_type, "limit": int(limit)})
        return self._call("GET", f"/v1/mentions/queue?{params}")

    def answer_mention(self, mention_id: int, body: dict):
        return self._call("POST", f"/v1/mentions/{int(mention_id)}/review", body)

    def mention_answers(self, page: int = 1000) -> list[dict]:
        return self._all_pages("/v1/mentions/answers", page)

    def mention_regression(self, page: int = 1000) -> list[dict]:
        return self._all_pages("/v1/mentions/regression", page)

    def error_cases(self, limit: int, examples: int = 3):
        return self._call("GET", f"/v1/error-cases?limit={int(limit)}&examples={int(examples)}")

    def _all_pages(self, path: str, page: int) -> list[dict]:
        rows = []
        while True:
            batch = self._call("GET", f"{path}?limit={page}&offset={len(rows)}")
            rows += batch
            if len(batch) < page:
                return rows

    def propose_patterns(self, patterns: list[dict]):
        return self._call("POST", "/v1/mention-patterns", patterns)

    def patterns(self, status: str = ""):
        return self._call("GET", "/v1/mention-patterns" + ("?" + urllib.parse.urlencode({"status": status})
                                                           if status else ""))

    def set_pattern_status(self, pattern_id: int, body: dict):
        return self._call("POST", f"/v1/mention-patterns/{int(pattern_id)}/status", body)
