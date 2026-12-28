"""HTTP face of the engine:

    uvicorn kie.api.app:create_app --factory --host 127.0.0.1 --port 8010
"""

import secrets

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from psycopg import DataError, IntegrityError
from psycopg.errors import RaiseException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..config import Settings, load_settings
from ..database import Database
from ..engine import Engine, build_engine
from ..pipeline.build import grade
from ..telemetry import instrument
from ..services.semantic import SemanticUnavailable


class TermIn(BaseModel):
    text: str = Field(max_length=200)
    variants: list[str] = []


class SightingIn(BaseModel):
    text: str = Field(max_length=200)
    sentence: str = Field(max_length=2000)
    start: int
    document_id: str | None = None


class ExpressionIn(BaseModel):
    text: str = Field(max_length=200)
    concept_id: str


class ConceptIn(BaseModel):
    name: str = Field(max_length=200)
    type: str
    definition: str = Field("", max_length=2000)


class NodeIn(BaseModel):
    name: str = Field(max_length=200)
    type: str
    parent_id: str | None = None
    concept_id: str | None = None
    description: str = Field("", max_length=2000)


class MoveIn(BaseModel):
    parent_id: str | None = None


class LabelIn(BaseModel):
    kind: str
    key: str = Field(max_length=200)
    judgment: str
    reviewer: str = Field(max_length=100)
    type: str = ""
    canonical: str = Field("", max_length=200)
    reviewer_type: str = "HUMAN"


class FactIn(BaseModel):
    cluster_id: str = Field(max_length=200)
    fact_id: str = Field(max_length=200)
    entities: list[dict] = Field(max_length=60)
    reviewer: str = Field(max_length=100)
    reviewer_type: str = "MODEL"


class ObservationsIn(BaseModel):
    source: str = Field(max_length=60)
    records: list[dict] = Field(max_length=2000)


class JudgmentIn(BaseModel):
    judgment: str
    reviewer_id: str = Field(max_length=100)
    reason: str = Field("", max_length=1000)


class EntityIn(BaseModel):
    name: str = Field(max_length=120)
    type: str
    context: str = Field("", max_length=2000)
    source: str = Field("nlp", max_length=60)


class TextIn(BaseModel):
    text: str = Field(max_length=20000)


class TextsIn(BaseModel):
    texts: list[str] = Field(max_length=64)


class RelationIn(BaseModel):
    subject: str
    predicate: str
    object: str
    evidence: str


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or load_settings()
    if not settings.api_key:
        raise RuntimeError("KIE_API_KEY must be set")
    if engine is None:
        db = Database(settings.database_url)
        db.migrate()
        engine = build_engine(db, settings.embedding_model)

    def authorised(x_kie_key: str = Header("")):
        if not secrets.compare_digest(x_kie_key.encode(), settings.api_key.encode()):
            raise HTTPException(401, "invalid key")

    app = FastAPI(title="Knowledge Intelligence Engine")
    instrument(app)

    @app.exception_handler(ValueError)
    def bad_request(_: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(IntegrityError)
    @app.exception_handler(DataError)
    @app.exception_handler(RaiseException)
    def rejected(_: Request, exc: Exception):
        return JSONResponse({"detail": str(exc).splitlines()[0]}, status_code=422)

    @app.exception_handler(SemanticUnavailable)
    def unavailable(_: Request, exc: SemanticUnavailable):
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    guard = [Depends(authorised)]

    def found(value):
        if value is None:
            raise HTTPException(404, "not found")
        return value

    @app.get("/v1/vocabulary", dependencies=guard)
    def spelling(q: str, limit: int = 20):
        return engine.vocabulary.search(q, limit)

    @app.get("/v1/vocabulary/{text}", dependencies=guard)
    def phrase(text: str):
        return found(engine.vocabulary.lookup(text))

    # Anything sent over HTTP is a candidate, proposed or draft until reviewed.
    @app.post("/v1/vocabulary", dependencies=guard)
    def add_phrase(body: TermIn):
        return {"created": engine.vocabulary.add(body.text, body.variants)}

    @app.post("/v1/vocabulary/observe", dependencies=guard)
    def observe(body: SightingIn):
        engine.vocabulary.observe(body.text, body.sentence, body.start, body.document_id)
        return {"stored": True}

    @app.post("/v1/vocabulary/express", dependencies=guard)
    def express(body: ExpressionIn):
        engine.vocabulary.express(body.text, body.concept_id)
        return {"stored": True}

    @app.post("/v1/concepts", dependencies=guard)
    def add_concept(body: ConceptIn):
        return {"id": engine.knowledge.add_concept(body.name, body.type, body.definition)}

    @app.post("/v1/tree/nodes", dependencies=guard)
    def add_node(body: NodeIn):
        return {"id": engine.knowledge.add_node(body.name, body.type, body.parent_id, body.concept_id,
                                                body.description)}

    @app.put("/v1/tree/nodes/{node_id}/parent", dependencies=guard)
    def move_node(node_id: str, body: MoveIn):
        engine.knowledge.move_node(node_id, body.parent_id)
        return {"stored": True}

    @app.get("/v1/tree/nodes/{node_id}/subtree", dependencies=guard)
    def subtree(node_id: str):
        return engine.knowledge.subtree(node_id)

    @app.get("/v1/tree/nodes/{node_id}/ancestors", dependencies=guard)
    def ancestors(node_id: str):
        return engine.knowledge.ancestors(node_id)

    @app.get("/v1/context/{word}", dependencies=guard)
    def context(word: str):
        return found(engine.context.describe(word))

    @app.post("/v1/semantic/embed", dependencies=guard)
    def embed(body: TextsIn):
        return {"model": engine.semantic.model_name, "vectors": engine.semantic.embed(body.texts)}

    @app.get("/v1/entities/reviewed", dependencies=guard)
    def reviewed():
        return engine.entity.reviewed()

    @app.post("/v1/entities/observations", dependencies=guard)
    def observations(body: ObservationsIn):
        return {"stored": engine.entity.observe(body.records, body.source)}

    @app.post("/v1/entities/resolve", dependencies=guard)
    def resolve(body: EntityIn):
        return engine.entity.resolve(body.name, body.type, body.context, body.source)

    @app.get("/v1/knowledge/{node}/relations", dependencies=guard)
    def relations(node: str):
        return engine.knowledge.neighbours(node)

    @app.post("/v1/knowledge/relations", dependencies=guard)
    def relate(body: RelationIn):
        engine.knowledge.relate(body.subject, body.predicate, body.object, body.evidence)
        return {"stored": True}

    @app.get("/v1/search", dependencies=guard)
    def search(q: str, limit: int = 10):
        return engine.search.search(q, limit)

    @app.get("/v1/priority", dependencies=guard)
    def priority(limit: int = 50):
        return engine.search.priority(limit)

    # Verdicts sent over HTTP are a person's.
    @app.post("/v1/claims/{claim_id}/judgments", dependencies=guard)
    def judge(claim_id: str, body: JudgmentIn):
        return {"status": engine.evaluation.judge(claim_id, body.judgment, "HUMAN", body.reviewer_id, body.reason)}

    @app.get("/v1/review/queue", dependencies=guard)
    def queue(kind: str, status: str = "candidate", limit: int = 50, q: str = "", fresh: bool = False):
        return engine.review.queue(kind, status, limit, q, fresh)

    @app.post("/v1/review/label", dependencies=guard)
    def label(body: LabelIn):
        return engine.review.label(body.kind, body.key, body.judgment, body.reviewer, body.type, body.canonical,
                                   body.reviewer_type)

    @app.get("/v1/review/facts", dependencies=guard)
    def facts(limit: int = 20, unnamed: bool = True):
        return engine.review.facts(limit, unnamed)

    @app.post("/v1/review/facts", dependencies=guard)
    def annotate_fact(body: FactIn):
        return engine.review.annotate_fact(body.cluster_id, body.fact_id, body.entities, body.reviewer,
                                           body.reviewer_type)

    @app.post("/v1/evaluation/story-api", dependencies=guard)
    def grade_story_api():
        return grade(engine.db)

    @app.post("/v1/retrieve", dependencies=guard)
    def retrieve(body: TextIn):
        return engine.retrieval.retrieve(body.text)

    return app
