"""HTTP face of the engine:

    uvicorn kie.api.app:create_app --factory --host 127.0.0.1 --port 8010
"""

import secrets
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from psycopg import DataError, IntegrityError
from psycopg.errors import RaiseException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from ..config import Settings, load_settings
from ..database import Database
from ..engine import Engine, build_engine
from ..pipeline.build import grade
from ..services.entity_rules import EntityRules
from ..telemetry import instrument
from ..services.semantic import SemanticUnavailable
from ..repositories.assertion import AssertionRepository
from ..repositories.link import LinkRepository
from ..repositories.mention import MentionRepository
from ..repositories.word import WordRepository
from ..services.error_cases import ErrorCases
from ..services.mention_patterns import MentionPatterns, Unproven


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


class EntityLabelIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: str
    judgment: str
    reviewer: str = Field(min_length=1, max_length=100)
    canonical: str = Field("", max_length=200)
    reviewer_type: str = "HUMAN"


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


Code = Annotated[str, Field(pattern=r"^[A-Z][A-Z_]{0,39}$")]
Reviewer = Literal["HUMAN", "MODEL"]


class MentionIn(BaseModel):
    field: str = Field(max_length=20)
    sentence: int
    start: int
    end: int
    text: str = Field(min_length=1, max_length=300)
    type: Code | None = None
    role: Code | None = None
    parent: int | None = Field(None, ge=0)
    uncertain: str | None = Field(None, max_length=40)
    left: str = Field("", max_length=80)
    right: str = Field("", max_length=80)


class MentionsIn(BaseModel):
    document: str = Field(min_length=1, max_length=100)
    pipeline_version: str = Field(min_length=1, max_length=60)
    mentions: list[MentionIn] = Field(max_length=2000)

    @model_validator(mode="after")
    def children_are_inside_their_parents(self):
        for index, child in enumerate(self.mentions):
            if child.parent is None:
                continue
            if child.parent >= index:
                raise ValueError("a parent must come before its child")
            parent = self.mentions[child.parent]
            if (parent.field, parent.sentence) != (child.field, child.sentence) \
                    or not (parent.start <= child.start and child.end <= parent.end) \
                    or parent.end - parent.start <= child.end - child.start:
                raise ValueError("a child must be written inside its parent")
        return self


class PointerIn(BaseModel):
    field: str = Field(max_length=20)
    sentence: int
    start: int
    end: int
    text: str = Field(min_length=1, max_length=300)


class EntityRefIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: Code


class ArgumentIn(BaseModel):
    role: Code
    mention: PointerIn | None = None
    entity: EntityRefIn | None = None
    value: str | None = Field(None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def points_to_one_thing(self):
        if sum(x is not None for x in (self.mention, self.entity, self.value)) != 1:
            raise ValueError("an argument is exactly one of mention, entity or value")
        return self


class AssertionIn(BaseModel):
    kind: Literal["EVENT", "RELATION", "FACT"]
    type: Code
    arguments: list[ArgumentIn] = Field(min_length=1, max_length=20)


class AssertionsIn(BaseModel):
    document: str = Field(min_length=1, max_length=100)
    pipeline_version: str = Field(min_length=1, max_length=60)
    assertions: list[AssertionIn] = Field(max_length=500)


class MentionReviewIn(BaseModel):
    type: Code | None = None
    role: Code | None = None
    reviewer_type: Reviewer
    reviewer: str = Field(min_length=1, max_length=100)


class PatternIn(BaseModel):
    left: str | None = Field(None, max_length=80)
    right: str | None = Field(None, max_length=80)
    parent_head: str | None = Field(None, max_length=80)
    inner_type: Code | Literal[""] | None = None
    type: Code
    role: Code | None = None
    proposed_by: str = Field(min_length=1, max_length=100)


class PatternStatusIn(BaseModel):
    status: Literal["candidate", "active", "disabled"]
    reviewer_type: Reviewer
    reviewer: str = Field(min_length=1, max_length=100)


class WordIn(BaseModel):
    kind: Literal["ACTION", "NOT_ACTION", "NEGATION", "PASSIVE", "PASSIVE_AGENT", "HONORIFIC"]
    word: str = Field(min_length=1, max_length=60)
    value: str = Field("", max_length=100)
    added_by: str = Field(min_length=1, max_length=100)


class RuleIn(BaseModel):
    name: str = Field(max_length=120)
    type: str
    judgment: str
    reviewer: str = Field(min_length=1, max_length=100)
    reviewer_type: str = "HUMAN"
    left: str = Field("", max_length=40)
    right: str = Field("", max_length=40)
    canonical: str = Field("", max_length=200)
    reason: str = Field("", max_length=300)


class DecideIn(BaseModel):
    name: str = Field(max_length=120)
    type: str
    text: str = Field(max_length=5000)


class BatchIn(BaseModel):
    items: list[DecideIn] = Field(max_length=200)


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

    def authorised(x_api_key: str = Header(""), x_kie_key: str = Header("")):
        # X-KIE-Key is still accepted so clients not yet redeployed keep working.
        supplied = x_api_key or x_kie_key
        if not secrets.compare_digest(supplied.encode(), settings.api_key.encode()):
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

    @app.get("/v1/entities/common", dependencies=guard)
    def common_names(seen: int = 100):
        return engine.entity.common_names(seen)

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

    @app.get("/v1/entities", dependencies=guard)
    def list_entities(status: str = "", type: str = "", q: str = "", limit: int = 50, offset: int = 0):
        """Read entities, filtered by status (candidate, approved, rejected), type and a part of the name."""
        return engine.review.entities(status, type, q, limit, offset)

    @app.get("/v1/entities/lookup", dependencies=guard)
    def read_entity(name: str, type: str):
        """One entity with every judgment made on it."""
        return found(engine.review.entity(name, type))

    @app.post("/v1/entities/label", dependencies=guard)
    def label_entity(body: EntityLabelIn):
        """Gives an entity a verdict (TRUE, FALSE or UNCERTAIN) and returns it with its judgments.
        Same rules as /v1/review/label: a model cannot overrule a person or the reference list."""
        engine.review.label("entity", body.name, body.judgment, body.reviewer, body.type, body.canonical,
                            body.reviewer_type)
        return found(engine.review.entity(body.name, body.type))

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

    @app.post("/v1/entity-rules", dependencies=guard)
    def add_rule(body: RuleIn):
        """A more specific rule is added as an exception; an earlier rule is never removed."""
        rule_id = EntityRules(engine.db).add(body.name, body.type, body.judgment, body.reviewer, body.reviewer_type,
                                             body.left, body.right, body.canonical, body.reason)
        return {"id": rule_id}

    @app.post("/v1/entity-rules/decide", dependencies=guard)
    def decide_rule(body: DecideIn):
        return EntityRules(engine.db).decide(body.name, body.type, body.text)

    @app.post("/v1/entity-rules/batch", dependencies=guard)
    def decide_batch(body: BatchIn):
        """One call per article. Names without rules get no verdict and nothing is counted against them."""
        rules = EntityRules(engine.db)
        return [{"name": i.name, "type": i.type, "verdicts": rules.decide(i.name, i.type, i.text)}
                for i in body.items]

    @app.get("/v1/entity-rules", dependencies=guard)
    def list_rules(name: str, type: str):
        return engine.db.all("SELECT id, left_word, right_word, judgment, canonical, reviewer_type, reviewer, "
                             "status, hits FROM entity_rules WHERE name = %s AND type = %s ORDER BY id",
                             (name, type))

    @app.post("/v1/mentions", dependencies=guard)
    def save_mentions(body: MentionsIn):
        rows = [m.model_dump() for m in body.mentions]
        return {"stored": MentionRepository(engine.db).save(body.document, body.pipeline_version, rows)}

    @app.get("/v1/mentions", dependencies=guard)
    def find_mentions(text: str | None = None, role: str | None = None, document: str | None = None,
                      start: int | None = None, inside: str | None = None, limit: int = 100):
        return MentionRepository(engine.db).find(text=text, role=role, document=document, start=start,
                                                 inside=inside, limit=max(1, min(limit, 500)))

    @app.get("/v1/mentions/queue", dependencies=guard)
    def mention_queue(reviewer_type: Reviewer = "MODEL", limit: int = 50):
        return MentionRepository(engine.db).queue(reviewer_type, max(1, min(limit, 200)))

    @app.post("/v1/mentions/{mention_id}/review", dependencies=guard)
    def review_mention(mention_id: int, body: MentionReviewIn):
        applied = found(MentionRepository(engine.db).answer(
            mention_id, body.type, body.role, body.reviewer_type, body.reviewer))
        return {"id": mention_id, "applied": applied}

    @app.get("/v1/mentions/answers", dependencies=guard)
    def mention_answers(limit: int = 1000, offset: int = 0):
        return MentionRepository(engine.db).answers(max(1, min(limit, 5000)), max(0, offset))

    @app.get("/v1/words", dependencies=guard)
    def list_words():
        return WordRepository(engine.db).active()

    @app.post("/v1/words", dependencies=guard)
    def add_words(body: Annotated[list[WordIn], Field(max_length=1000)]):
        return {"added": WordRepository(engine.db).add([w.model_dump() for w in body])}

    @app.get("/v1/mention-patterns", dependencies=guard)
    def list_patterns(status: str | None = None):
        return MentionPatterns(engine.db).find(status)

    @app.post("/v1/mention-patterns", dependencies=guard)
    def propose_patterns(body: Annotated[list[PatternIn], Field(max_length=500)]):
        return MentionPatterns(engine.db).propose([p.model_dump() for p in body])

    @app.post("/v1/mention-patterns/{pattern_id}/status", dependencies=guard)
    def set_pattern_status(pattern_id: int, body: PatternStatusIn):
        try:
            changed = found(MentionPatterns(engine.db).set_status(
                pattern_id, body.status, body.reviewer_type, body.reviewer))
        except Unproven as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"id": pattern_id, "changed": changed}

    @app.get("/v1/entity-documents", dependencies=guard)
    def entity_documents(name: str, type: str, role: str | None = None, limit: int = 100, offset: int = 0):
        return LinkRepository(engine.db).documents(name, type, role, max(1, min(limit, 1000)), max(0, offset))

    @app.get("/v1/error-cases", dependencies=guard)
    def error_cases(limit: int = 100, examples: int = 3):
        return ErrorCases(engine.db).groups(max(1, min(limit, 500)), max(0, min(examples, 20)))

    @app.get("/v1/mentions/regression", dependencies=guard)
    def regression_set(limit: int = 1000, offset: int = 0):
        return ErrorCases(engine.db).regression(max(1, min(limit, 5000)), max(0, offset))

    @app.post("/v1/assertions", dependencies=guard)
    def save_assertions(body: AssertionsIn):
        rows = [a.model_dump() for a in body.assertions]
        return {"stored": AssertionRepository(engine.db).save(body.document, body.pipeline_version, rows)}

    @app.get("/v1/assertions", dependencies=guard)
    def find_assertions(name: str | None = None, type: str | None = None, kind: str | None = None,
                        assertion_type: str | None = None, document: str | None = None,
                        limit: int = 100, offset: int = 0):
        if (name is None) != (type is None):
            raise ValueError("name and type go together")
        return AssertionRepository(engine.db).find(
            entity=None if name is None else (name, type), kind=kind, assertion_type=assertion_type,
            document=document, limit=max(1, min(limit, 500)), offset=max(0, offset))

    @app.post("/v1/retrieve", dependencies=guard)
    def retrieve(body: TextIn):
        return engine.retrieval.retrieve(body.text)

    return app
