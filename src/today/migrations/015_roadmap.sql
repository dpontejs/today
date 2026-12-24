-- The study roadmap (feature 13): steps in one sequence, without dates. A step that is done with an empty note
-- is a step whose note was skipped.
CREATE TABLE roadmap_stages (
    key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    position INTEGER NOT NULL
);

CREATE TABLE roadmap_steps (
    key TEXT PRIMARY KEY,
    stage_key TEXT NOT NULL REFERENCES roadmap_stages(key),
    position INTEGER NOT NULL,
    lane TEXT NOT NULL CHECK (lane IN ('eng', 'ml')),
    kind TEXT NOT NULL CHECK (kind IN ('reading', 'course', 'review', 'deliverable')),
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    note_md TEXT NOT NULL DEFAULT '',
    done_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX roadmap_steps_stage ON roadmap_steps(stage_key, position);
