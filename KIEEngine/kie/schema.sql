CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Phrase layer: what is observed -------------------------------------------
CREATE TABLE IF NOT EXISTS phrases (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_text  text NOT NULL,
    normalized_text text NOT NULL,
    language        text NOT NULL DEFAULT 'vi',
    token_count     integer NOT NULL,
    status          text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'approved', 'rejected')),
    frequency       bigint NOT NULL DEFAULT 0,
    first_seen_at   timestamptz,
    last_seen_at    timestamptz,
    UNIQUE (language, normalized_text)
);
CREATE INDEX IF NOT EXISTS phrases_trgm ON phrases USING gin (normalized_text gin_trgm_ops);
CREATE TABLE IF NOT EXISTS phrase_variants (
    phrase_id       uuid NOT NULL REFERENCES phrases ON DELETE CASCADE,
    variant_text    text NOT NULL,
    normalized_text text NOT NULL,
    PRIMARY KEY (phrase_id, normalized_text)
);
CREATE INDEX IF NOT EXISTS phrase_variants_text ON phrase_variants (normalized_text);

-- Semantic layer: what it means --------------------------------------------
CREATE TABLE IF NOT EXISTS concepts (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_name text NOT NULL,
    definition     text NOT NULL DEFAULT '',
    concept_type   text NOT NULL CHECK (concept_type IN ('ENTITY', 'ACTION', 'EVENT', 'ATTRIBUTE', 'ABSTRACT')),
    status         text NOT NULL DEFAULT 'PROPOSED' CHECK (status IN ('PROPOSED', 'VERIFIED', 'REJECTED')),
    confidence     real CHECK (confidence BETWEEN 0 AND 1)
);
CREATE TABLE IF NOT EXISTS phrase_concepts (
    phrase_id     uuid NOT NULL REFERENCES phrases ON DELETE CASCADE,
    concept_id    uuid NOT NULL REFERENCES concepts ON DELETE CASCADE,
    relation_type text NOT NULL DEFAULT 'EXPRESSES',
    PRIMARY KEY (phrase_id, concept_id, relation_type)
);
CREATE TABLE IF NOT EXISTS phrase_contexts (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    phrase_id     uuid NOT NULL REFERENCES phrases ON DELETE CASCADE,
    concept_id    uuid REFERENCES concepts ON DELETE SET NULL,
    document_id   text,
    sentence_text text NOT NULL,
    start_offset  integer NOT NULL,
    end_offset    integer NOT NULL,
    context_hash  text GENERATED ALWAYS AS (md5(sentence_text)) STORED,
    extracted_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (0 <= start_offset AND start_offset < end_offset),
    UNIQUE (phrase_id, context_hash, start_offset)
);
CREATE INDEX IF NOT EXISTS phrase_contexts_search ON phrase_contexts
    USING gin (to_tsvector('simple', sentence_text));

-- Knowledge tree -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS knowledge_nodes (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_id   uuid REFERENCES knowledge_nodes ON DELETE RESTRICT,
    concept_id  uuid REFERENCES concepts,
    node_type   text NOT NULL CHECK (node_type IN ('DOMAIN', 'CATEGORY', 'CONCEPT', 'SUBCONCEPT')),
    name        text NOT NULL,
    description text NOT NULL DEFAULT '',
    status      text NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'VERIFIED', 'DEPRECATED')),
    version     integer NOT NULL DEFAULT 1,
    UNIQUE NULLS NOT DISTINCT (parent_id, name)
);
CREATE INDEX IF NOT EXISTS knowledge_nodes_concept ON knowledge_nodes (concept_id);
CREATE TABLE IF NOT EXISTS knowledge_node_closure (
    ancestor_id   uuid NOT NULL REFERENCES knowledge_nodes ON DELETE CASCADE,
    descendant_id uuid NOT NULL REFERENCES knowledge_nodes ON DELETE CASCADE,
    depth         integer NOT NULL,
    PRIMARY KEY (ancestor_id, descendant_id)
);
CREATE INDEX IF NOT EXISTS knowledge_node_closure_down ON knowledge_node_closure (descendant_id);

-- The closure table is kept by the database, so no writer can leave it stale.
CREATE OR REPLACE FUNCTION kie_tree_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('kie-tree'));  -- one tree change at a time
    IF TG_OP = 'UPDATE' AND NEW.parent_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM knowledge_node_closure WHERE ancestor_id = NEW.id AND descendant_id = NEW.parent_id
    ) THEN
        RAISE EXCEPTION 'a node cannot be moved under itself';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION kie_tree_closure() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO knowledge_node_closure VALUES (NEW.id, NEW.id, 0);
        INSERT INTO knowledge_node_closure
            SELECT ancestor_id, NEW.id, depth + 1 FROM knowledge_node_closure WHERE descendant_id = NEW.parent_id;
    ELSIF NEW.parent_id IS DISTINCT FROM OLD.parent_id THEN
        DELETE FROM knowledge_node_closure
         WHERE descendant_id IN (SELECT descendant_id FROM knowledge_node_closure WHERE ancestor_id = NEW.id)
           AND ancestor_id NOT IN (SELECT descendant_id FROM knowledge_node_closure WHERE ancestor_id = NEW.id);
        INSERT INTO knowledge_node_closure
            SELECT up.ancestor_id, down.descendant_id, up.depth + down.depth + 1
              FROM knowledge_node_closure up CROSS JOIN knowledge_node_closure down
             WHERE up.descendant_id = NEW.parent_id AND down.ancestor_id = NEW.id;
    END IF;
    RETURN NULL;
END $$;
CREATE OR REPLACE TRIGGER knowledge_nodes_guard BEFORE INSERT OR UPDATE OF parent_id ON knowledge_nodes
    FOR EACH ROW EXECUTE FUNCTION kie_tree_guard();
CREATE OR REPLACE TRIGGER knowledge_nodes_closure AFTER INSERT OR UPDATE OF parent_id ON knowledge_nodes
    FOR EACH ROW EXECUTE FUNCTION kie_tree_closure();

CREATE TABLE IF NOT EXISTS entities (
    name       text NOT NULL,
    type       text NOT NULL,
    status     text NOT NULL DEFAULT 'candidate',
    canonical  text,
    source     text,
    count      integer NOT NULL DEFAULT 0,
    found_by   text[] NOT NULL DEFAULT '{}',
    examples   text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    seen_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (name, type)
);
CREATE INDEX IF NOT EXISTS entities_canonical ON entities (canonical, type);
CREATE INDEX IF NOT EXISTS entities_queue ON entities (status, count DESC);

CREATE TABLE IF NOT EXISTS context_words (
    word          text PRIMARY KEY,
    canonical     text NOT NULL,
    default_sense text NOT NULL
);
CREATE TABLE IF NOT EXISTS context_classes (
    name   text PRIMARY KEY,
    values text[] NOT NULL
);
CREATE TABLE IF NOT EXISTS context_rules (
    id        text PRIMARY KEY,
    word      text NOT NULL REFERENCES context_words,
    sense     text NOT NULL,
    condition jsonb NOT NULL,
    status    text NOT NULL DEFAULT 'active',
    trust     real,
    correct   integer,
    wrong     integer
);
CREATE TABLE IF NOT EXISTS context_cases (
    key       text PRIMARY KEY,
    word      text NOT NULL,
    text      text NOT NULL,
    start_pos integer NOT NULL,
    seen      integer NOT NULL DEFAULT 0,
    verdict   text,
    reviewer  text
);
CREATE INDEX IF NOT EXISTS context_cases_word ON context_cases (word) WHERE verdict IS NOT NULL;

CREATE TABLE IF NOT EXISTS concept_relations (
    subject_id uuid NOT NULL REFERENCES concepts ON DELETE CASCADE,
    predicate  text NOT NULL,
    object_id  uuid NOT NULL REFERENCES concepts ON DELETE CASCADE,
    status     text NOT NULL DEFAULT 'candidate',
    evidence   text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (subject_id, predicate, object_id),
    CHECK (subject_id <> object_id)
);
CREATE INDEX IF NOT EXISTS concept_relations_object ON concept_relations (object_id);

-- What story-api published, as KIE received it ------------------------------
CREATE TABLE IF NOT EXISTS source_documents (
    cluster_id    text PRIMARY KEY,
    title         text NOT NULL,
    category      text,
    entities      jsonb NOT NULL DEFAULT '{}',
    facts         jsonb NOT NULL DEFAULT '[]',
    article_count integer NOT NULL DEFAULT 0,
    updated_at    timestamptz,
    fetched_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sync_state (name text PRIMARY KEY, cursor text NOT NULL);

-- Phase 2: relations between phrases, and embeddings -------------------------
CREATE TABLE IF NOT EXISTS phrase_relations (
    source_phrase_id uuid NOT NULL REFERENCES phrases ON DELETE CASCADE,
    target_phrase_id uuid NOT NULL REFERENCES phrases ON DELETE CASCADE,
    relation_type    text NOT NULL CHECK (relation_type IN ('ALIAS', 'CO_OCCURS_WITH', 'SIMILAR_TO', 'RELATED_TO')),
    confidence       real,
    evidence_count   integer NOT NULL DEFAULT 0,
    verification_status text NOT NULL DEFAULT 'PENDING'
                     CHECK (verification_status IN ('PENDING', 'ACCEPTED', 'REJECTED')),
    PRIMARY KEY (source_phrase_id, target_phrase_id, relation_type)
);
CREATE TABLE IF NOT EXISTS embedding_models (
    name text PRIMARY KEY, dimensions integer NOT NULL);
CREATE TABLE IF NOT EXISTS phrase_embeddings (
    phrase_id uuid NOT NULL REFERENCES phrases ON DELETE CASCADE,
    model     text NOT NULL REFERENCES embedding_models,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (phrase_id, model)
);
CREATE INDEX IF NOT EXISTS phrase_embeddings_hnsw ON phrase_embeddings USING hnsw (embedding vector_cosine_ops);

-- Phase 3: claims, judgments, evidence, annotation ---------------------------
CREATE TABLE IF NOT EXISTS knowledge_claims (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_type text NOT NULL,
    subject_id   text NOT NULL,
    predicate    text NOT NULL,
    object_type  text NOT NULL DEFAULT 'value',
    object_id    text NOT NULL,
    source_type  text NOT NULL CHECK (source_type IN ('MODEL', 'HUMAN', 'RULE', 'REFERENCE')),
    status       text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'ACCEPTED', 'REJECTED')),
    UNIQUE (subject_type, subject_id, predicate, object_type, object_id)
);
CREATE TABLE IF NOT EXISTS knowledge_judgments (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id      uuid NOT NULL REFERENCES knowledge_claims,
    judgment      text NOT NULL CHECK (judgment IN ('TRUE', 'FALSE', 'UNCERTAIN')),
    reviewer_type text NOT NULL CHECK (reviewer_type IN ('HUMAN', 'MODEL', 'RULE')),
    reviewer_id   text NOT NULL,
    confidence    real,
    reason        text NOT NULL DEFAULT '',
    created_at    timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS knowledge_judgments_claim ON knowledge_judgments (claim_id, judgment);
CREATE TABLE IF NOT EXISTS knowledge_evidence (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id      uuid NOT NULL REFERENCES knowledge_claims,
    evidence_type text NOT NULL CHECK (evidence_type IN ('SUPPORT', 'CONTRADICT')),
    source_id     text NOT NULL,
    excerpt       text NOT NULL DEFAULT '',
    UNIQUE (claim_id, source_id, evidence_type)
);

-- Phase 4: what deserves deeper analysis. Labels are independent, not one enum.
CREATE TABLE IF NOT EXISTS phrase_profiles (
    phrase_id         uuid PRIMARY KEY REFERENCES phrases ON DELETE CASCADE,
    frequency_score   real NOT NULL,
    specificity_score real NOT NULL,
    ambiguity_score   real NOT NULL,
    domain_dependency_score real NOT NULL,
    uncertainty_score real NOT NULL,
    error_impact_score real NOT NULL,
    priority_score    real NOT NULL,
    labels            text[] NOT NULL DEFAULT '{}',
    profile_version   integer NOT NULL
);
CREATE INDEX IF NOT EXISTS phrase_profiles_priority ON phrase_profiles (priority_score DESC);

-- Phase 5: controlled change -------------------------------------------------
CREATE TABLE IF NOT EXISTS knowledge_releases (
    version    integer PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
    note       text NOT NULL,
    metrics    jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS knowledge_release_items (
    version integer NOT NULL REFERENCES knowledge_releases ON DELETE CASCADE,
    kind    text NOT NULL,
    item_id text NOT NULL,
    PRIMARY KEY (version, kind, item_id)
);

-- facts a reviewer has read, with the names they contain: labelled sentences for later evaluation
CREATE TABLE IF NOT EXISTS fact_annotations (
    cluster_id    text NOT NULL,
    fact_id       text NOT NULL,
    text          text NOT NULL,
    entities      jsonb NOT NULL,
    reviewer      text NOT NULL,
    reviewer_type text NOT NULL CHECK (reviewer_type IN ('HUMAN', 'MODEL')),
    created_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (cluster_id, fact_id)
);

-- Context rules for names: a verdict for a name when its neighbours match. The most specific
-- rule that matches decides; a conflicting rule at the same specificity is not applied.
-- Rules are never deleted: a wrong rule is disabled and a more specific exception is added.
CREATE TABLE IF NOT EXISTS entity_rules (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          text NOT NULL,
    type          text NOT NULL,
    left_word     text NOT NULL DEFAULT '',
    right_word    text NOT NULL DEFAULT '',
    judgment      text NOT NULL CHECK (judgment IN ('TRUE', 'FALSE')),
    canonical     text NOT NULL DEFAULT '',
    reviewer_type text NOT NULL CHECK (reviewer_type IN ('HUMAN', 'MODEL')),
    reviewer      text NOT NULL,
    reason        text NOT NULL DEFAULT '',
    status        text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    hits          integer NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS entity_rules_name ON entity_rules (name, type) WHERE status = 'active';
