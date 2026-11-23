"""Routes a verified inbound webhook event to the handler registered for its
source and event-type prefix. Shared by every webhook source: a source
registers `(source, "composition.", handler)` and the one HTTP endpoint
(api/routes_webhooks.py) serves them all.

An unknown event type is NOT an error: the sender should not retry something
this service will never act on.
"""

from collections.abc import Callable


class WebhookDispatcher:
    def __init__(self):
        self._routes: dict[str, list[tuple[str, Callable[[dict], dict]]]] = {}

    def register(self, source: str, event_prefix: str, handler: Callable[[dict], dict]):
        self._routes.setdefault(source, []).append((event_prefix, handler))

    def has_source(self, source: str) -> bool:
        return source in self._routes

    def dispatch(self, source: str, event: dict) -> dict:
        event_type = event["type"]
        # Longest prefix first, so "composition.completed" beats "composition.".
        for prefix, handler in sorted(
            self._routes.get(source, []), key=lambda route: -len(route[0])
        ):
            if event_type.startswith(prefix):
                return handler(event)
        return {"handled": False, "reason": "unknown_event_type"}
