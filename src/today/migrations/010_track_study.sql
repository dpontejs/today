-- Studies S2 (feature 11): practice-exam attempts and the error notebook of certification tracks.
CREATE TABLE track_attempts (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    taken_at TEXT NOT NULL,
    correct INTEGER NOT NULL,
    total INTEGER NOT NULL,
    scaled INTEGER,
    by_domain_json TEXT NOT NULL DEFAULT '{}',
    notes TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (track_id, source)
);

CREATE TABLE track_errors (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    attempt_id INTEGER REFERENCES track_attempts(id) ON DELETE SET NULL,
    origin TEXT NOT NULL,
    task TEXT NOT NULL,
    domain TEXT NOT NULL,
    skill TEXT,
    scenario TEXT,
    keywords TEXT,
    chosen TEXT,
    chosen_why TEXT,
    correct_answer TEXT,
    others_why TEXT,
    error_type TEXT CHECK (error_type IN ('knowledge', 'reading', 'trap')),
    rule TEXT NOT NULL,
    reviewed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX track_errors_track ON track_errors (track_id, domain)
