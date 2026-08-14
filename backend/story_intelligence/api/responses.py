"""Shared JSON response for all story_intelligence API routes.

FastAPI runs its own `jsonable_encoder` on any plain dict/list a route
returns, before a `default_response_class` ever sees it -- and that encoder
doesn't know how to handle a raw `ObjectId`. Returning a `Response`
instance directly (this class) is the one thing FastAPI special-cases to
skip that step entirely, so every route below returns
`MongoJSONResponse(...)` rather than a bare dict. `bson.json_util` encodes
ObjectId/datetime as MongoDB extended JSON, and the Flask client decodes
with `json_util.loads`, so callers get back real `datetime`/`ObjectId`
values instead of strings -- templates that call e.g. `.strftime(...)` on a
timestamp keep working unchanged.
"""

from bson import json_util
from fastapi.responses import JSONResponse


class MongoJSONResponse(JSONResponse):
    def render(self, content) -> bytes:
        return json_util.dumps(content).encode("utf-8")
