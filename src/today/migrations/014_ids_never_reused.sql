-- AUTOINCREMENT: the id of a deleted project or card is never given to a new one, so a page left open cannot act on
-- the wrong project. SQLite needs the tables rebuilt. Dropping `projects` deletes the rows that reference it, so the
-- new cards and tags reference the new tables, and the old ones are dropped from the children up.
CREATE TABLE projects_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    idea_md TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'idea' CHECK (status IN ('idea', 'active', 'done', 'dropped')),
    evaluation_json TEXT,
    evaluated_at TEXT,
    repo_url TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

INSERT INTO projects_new (id, name, idea_md, status, evaluation_json, evaluated_at, repo_url, created_at, updated_at)
SELECT id, name, idea_md, status, evaluation_json, evaluated_at, repo_url, created_at, updated_at FROM projects;

CREATE TABLE project_cards_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects_new(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT 'backlog' CHECK (stage IN ('backlog', 'doing', 'done')),
    position INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    stage_at TEXT NOT NULL
);

INSERT INTO project_cards_new (id, project_id, title, description, stage, position, created_at, updated_at, stage_at)
SELECT id, project_id, title, description, stage, position, created_at, updated_at, stage_at FROM project_cards;

CREATE TABLE card_tags_new (
    card_id INTEGER NOT NULL REFERENCES project_cards_new(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (card_id, tag)
);

INSERT INTO card_tags_new (card_id, tag) SELECT card_id, tag FROM card_tags;

DROP TABLE card_tags;

DROP TABLE project_cards;

DROP TABLE projects;

ALTER TABLE projects_new RENAME TO projects;

ALTER TABLE project_cards_new RENAME TO project_cards;

ALTER TABLE card_tags_new RENAME TO card_tags;

CREATE INDEX project_cards_board ON project_cards (project_id, stage, position)
