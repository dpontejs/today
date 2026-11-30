-- Studies (feature 11): tracks (course, certification, book) that own items, and domains for certifications.
CREATE TABLE tracks (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('course', 'certification', 'book')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'done', 'dropped')),
    target_date TEXT,
    url TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE track_domains (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    weight REAL,
    UNIQUE (track_id, code)
);

ALTER TABLE items ADD COLUMN track_id INTEGER REFERENCES tracks(id) ON DELETE SET NULL;

CREATE INDEX items_track ON items (track_id)
