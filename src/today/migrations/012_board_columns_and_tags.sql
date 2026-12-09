-- Board like an issue tracker (feature 12, C4): backlog, doing, done, a description and free tags per card.
-- The table is rebuilt because SQLite cannot change a CHECK.
CREATE TABLE project_cards_new (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT 'backlog' CHECK (stage IN ('backlog', 'doing', 'done')),
    position INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Cards 1 to 84 were copied from old notes, and the owner asked for them to start as done.
-- What was in "next" stays above what was only noted.
INSERT INTO project_cards_new (id, project_id, title, stage, position, created_at, updated_at)
SELECT id, project_id, body, CASE WHEN stage = 'done' OR id <= 84 THEN 'done' ELSE 'backlog' END,
       CASE WHEN stage = 'next' THEN position - 100000 ELSE position END, created_at, updated_at
FROM project_cards;

DROP TABLE project_cards;

ALTER TABLE project_cards_new RENAME TO project_cards;

CREATE INDEX project_cards_board ON project_cards (project_id, stage, position);

CREATE TABLE card_tags (
    card_id INTEGER NOT NULL REFERENCES project_cards(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (card_id, tag)
);

-- These two prefixes were tags in disguise.
INSERT INTO card_tags SELECT id, 'medidor' FROM project_cards WHERE title LIKE 'Medidor: %';

INSERT INTO card_tags SELECT id, 'prancheta' FROM project_cards WHERE title LIKE 'Prancheta: %';

UPDATE project_cards SET title = substr(title, 10) WHERE title LIKE 'Medidor: %';

UPDATE project_cards SET title = substr(title, 12) WHERE title LIKE 'Prancheta: %'
