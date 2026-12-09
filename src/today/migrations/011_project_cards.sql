-- Project boards (feature 12): what was noticed (inbox), what comes next (next, in priority order), done.
CREATE TABLE project_cards (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'inbox' CHECK (stage IN ('inbox', 'next', 'done')),
    position INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX project_cards_board ON project_cards (project_id, stage, position)
