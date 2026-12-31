-- Words the extractor reads: what a word means to it is a row here, not a constant in story-api.
CREATE TABLE IF NOT EXISTS nlp.word (
    kind       text NOT NULL CHECK (kind IN ('ACTION', 'NOT_ACTION', 'NEGATION', 'PASSIVE', 'PASSIVE_AGENT',
                                             'HONORIFIC')),
    word       text NOT NULL,              -- NFC, lower case
    value      text NOT NULL DEFAULT '',   -- ACTION: "action:EVENT_TYPE"
    status     text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    added_by   text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, word)
);
