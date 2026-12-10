-- When a card entered its current column: the date the board shows and filters by (feature 12, C5).
-- For the cards that already exist the best guess is their last change.
ALTER TABLE project_cards ADD COLUMN stage_at TEXT NOT NULL DEFAULT '';

UPDATE project_cards SET stage_at = updated_at
