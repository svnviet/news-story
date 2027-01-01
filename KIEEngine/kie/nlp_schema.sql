-- Mentions found in articles (docs/nlp-database-design.md). Types and roles are rows, so a new
-- one needs no change here. Article text stays in MongoDB; only the mention's own words are kept.
CREATE SCHEMA IF NOT EXISTS nlp;

CREATE TABLE IF NOT EXISTS nlp.type (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    family    text NOT NULL,                 -- 'entity' (what it is) or 'role' (what it does here)
    code      text NOT NULL,
    parent_id bigint REFERENCES nlp.type,
    UNIQUE (family, code)
);

CREATE TABLE IF NOT EXISTS nlp.run (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id      text NOT NULL,          -- the article's id where it lives
    pipeline_version text NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, pipeline_version)
);

CREATE TABLE IF NOT EXISTS nlp.mention (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id    bigint NOT NULL REFERENCES nlp.run ON DELETE CASCADE,
    parent_id bigint REFERENCES nlp.mention ON DELETE CASCADE,  -- "Việt Nam" inside a longer name
    field     text NOT NULL,                 -- title, summary, body
    sentence  integer NOT NULL,
    start_pos integer NOT NULL,
    end_pos   integer NOT NULL,
    text      text NOT NULL,
    type_id   bigint REFERENCES nlp.type,
    role_id   bigint REFERENCES nlp.type
);
CREATE INDEX IF NOT EXISTS mention_run ON nlp.mention (run_id);
CREATE INDEX IF NOT EXISTS mention_parent ON nlp.mention (parent_id);
CREATE INDEX IF NOT EXISTS mention_text ON nlp.mention (lower(text), type_id);

-- Why a mention is not certain (null: it is), and the few words around it that a judge needs.
ALTER TABLE nlp.mention ADD COLUMN IF NOT EXISTS uncertain text;
ALTER TABLE nlp.mention ADD COLUMN IF NOT EXISTS left_text text NOT NULL DEFAULT '';
ALTER TABLE nlp.mention ADD COLUMN IF NOT EXISTS right_text text NOT NULL DEFAULT '';

-- A judgment on one occurrence, kept apart from what the extractor predicted. Keyed by the occurrence,
-- not the mention's row, so that sending the article again never loses it.
CREATE TABLE IF NOT EXISTS nlp.answer (
    document_id       text NOT NULL,
    field             text NOT NULL,
    sentence          integer NOT NULL,
    start_pos         integer NOT NULL,
    end_pos           integer NOT NULL,
    text              text NOT NULL,
    type_id           bigint REFERENCES nlp.type,   -- null: the reviewer could not tell
    role_id           bigint REFERENCES nlp.type,
    reviewer_type     text NOT NULL CHECK (reviewer_type IN ('HUMAN', 'MODEL')),  -- a person's answer stands
    reviewer          text NOT NULL,
    -- what was being judged, as it was when first answered
    predicted_type_id bigint REFERENCES nlp.type,
    predicted_role_id bigint REFERENCES nlp.type,
    parent_text       text,
    parent_type_id    bigint REFERENCES nlp.type,
    left_text         text NOT NULL,
    right_text        text NOT NULL,
    updated_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, field, sentence, start_pos, end_pos, text)
);

-- What the surroundings say about a name, learnt from answers. Its evidence is counted from
-- nlp.answer when read; only the decision to use it or not is stored.
CREATE TABLE IF NOT EXISTS nlp.pattern (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    left_words     text NOT NULL DEFAULT '',   -- '' = any
    right_words    text NOT NULL DEFAULT '',
    parent_head    text NOT NULL DEFAULT '',   -- the first words of the longer name
    inner_type     text NOT NULL DEFAULT '',   -- what the extractor proposed
    type_id        bigint NOT NULL REFERENCES nlp.type,
    role_id        bigint REFERENCES nlp.type,
    proposed_by    text NOT NULL,
    status         text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'active', 'disabled')),
    status_by_type text NOT NULL DEFAULT '',
    status_by      text NOT NULL DEFAULT '',
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (left_words, right_words, parent_head, inner_type)
);

-- Which entity a written name of a type is: an approved name, or an approved alias of an approved one.
-- Read from public.entities each time, so a later review needs no re-linking. (name, type) is all an
-- entity is here: two people with one name are one row.
CREATE INDEX IF NOT EXISTS mention_written ON nlp.mention (text);
CREATE OR REPLACE VIEW nlp.entity_link AS
    SELECT e.name AS written, e.type, target.name AS entity
      FROM public.entities e
      JOIN public.entities target ON target.type = e.type AND target.name = COALESCE(e.canonical, e.name)
     WHERE e.status = 'approved' AND target.status = 'approved'
       AND COALESCE(target.canonical, target.name) = target.name;

-- A mention's entity: by the answered type if there is one, else the predicted type of a certain mention.
CREATE OR REPLACE VIEW nlp.mention_entity AS
    SELECT m.id AS mention_id, l.type, l.entity
      FROM nlp.mention m
      JOIN nlp.run r ON r.id = m.run_id
      LEFT JOIN nlp.answer a ON (a.document_id, a.field, a.sentence, a.start_pos, a.end_pos, a.text)
                              = (r.document_id, m.field, m.sentence, m.start_pos, m.end_pos, m.text)
      JOIN nlp.type t ON t.id = CASE WHEN a.document_id IS NOT NULL THEN a.type_id
                                     WHEN m.uncertain IS NULL THEN m.type_id END
      JOIN nlp.entity_link l ON l.written = m.text AND l.type = t.code;

-- Events, relations and facts (nlp.type families 'event', 'relation', 'fact'). One saved set per
-- document and pipeline version; the last saved is the document's.
CREATE TABLE IF NOT EXISTS nlp.assertion_set (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id      text NOT NULL,
    pipeline_version text NOT NULL,
    UNIQUE (document_id, pipeline_version)
);
CREATE TABLE IF NOT EXISTS nlp.assertion (
    id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    set_id  bigint NOT NULL REFERENCES nlp.assertion_set ON DELETE CASCADE,
    type_id bigint NOT NULL REFERENCES nlp.type
);
CREATE INDEX IF NOT EXISTS assertion_set_id ON nlp.assertion (set_id);
-- An argument is a mention (by occurrence, as answers are), an entity or a plain value.
CREATE TABLE IF NOT EXISTS nlp.argument (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assertion_id bigint NOT NULL REFERENCES nlp.assertion ON DELETE CASCADE,
    role_id      bigint NOT NULL REFERENCES nlp.type,
    field        text,
    sentence     integer,
    start_pos    integer,
    end_pos      integer,
    text         text,
    entity_name  text,
    entity_type  text,
    value        text,
    CHECK (num_nonnulls(text, entity_name, value) = 1)
);
CREATE INDEX IF NOT EXISTS argument_assertion ON nlp.argument (assertion_id);
