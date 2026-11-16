"""A minimal in-process stand-in for the OBS platform: records what the
svn-obskit SDK sends (registration, heartbeats, jobs, workflow event batches).
Used by the telemetry tests and by scripts/verify_obs_integration.py."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeObs:
    def __init__(self):
        self.requests = []  # (path, body, headers)
        self._lock = threading.Lock()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                with owner._lock:
                    owner.requests.append((self.path, body, dict(self.headers)))
                if self.path == "/services/register":
                    reply = {"service_id": "S1"}
                elif self.path == "/workers/register":
                    reply = {"id": "W-" + body["worker_name"]}
                else:
                    reply = {}
                data = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def jobs(self):
        with self._lock:
            return [b for p, b, _ in self.requests if p == "/jobs"]

    def events(self):
        with self._lock:
            return [
                e
                for p, b, _ in self.requests
                if p == "/events/batch"
                for e in b.get("events", [])
            ]

    def wait_for(self, predicate, timeout=8.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.05)
        return predicate()
