# 11 · Studies: courses, certifications and books, with progress, error notebook and practice scores

- **Date:** 2026-11-30
- **Status:** S1 delivered (PR #22) · S2 in review
- **ADRs:** —
- **Slices:** S1 tracks + Studies tab + item ownership · S2 error notebook + practice attempts (one PR each)
- **Superseded in part:** [12](12-compartments.md) C1 removed the Estudo block; study items left Today, calendar and push

## Goal

A "Studies" section for what I am studying now (courses, certifications, technical books). Each **track** owns
its items, so study goals and reminders stop mixing with the rest of my day, and shows **progress**. For
certifications it also keeps an **error notebook** (each missed question, its rule for the exam) and the
**score of each practice exam**, total and per domain, to see whether I am ready. Why now: MLA-C02 on
2027-01-08 has ~20 loose `roadmap:MC:*` items in the same list as everything else, and more certifications follow.

## Out of scope

Generating study plans; reading Skill Builder or any course site; flashcards/spaced repetition; chart
libraries (bars are CSS); editing errors or attempts in the UI (MCP edits; UI only adds and marks reviewed);
topic notes per domain (they stay in each study repo, e.g. `aws-mla-c02-prep/notes/`).

## Contracts — S1

- Migration `009_tracks.sql`:
  `tracks(id, key TEXT UNIQUE NOT NULL, name, kind CHECK IN ('course','certification','book'), status CHECK IN
  ('active','paused','done','dropped') DEFAULT 'active', target_date TEXT NULL, url TEXT NULL, created_at, updated_at)`;
  `track_domains(id, track_id → tracks ON DELETE CASCADE, code TEXT, name, weight REAL NULL, UNIQUE(track_id, code))`;
  `ALTER TABLE items ADD COLUMN track_id INTEGER NULL REFERENCES tracks(id) ON DELETE SET NULL`.
- `progress(track) = done / total` over its items; `None` when it has no items.
- Today page: items with a `track_id` leave `late`/`today`/`next` and render in a separate **Estudo** block with
  the same three groups (track key as a tag); `next_item_id` comes only from the main lists; `done_today` keeps
  both (done/reopen swaps the row in place, wherever it is). Calendar, push reminders and MCP `list_items` are
  unchanged (`list_items` rows gain `track_id`).
- Tracks are never deleted (status `dropped` instead); `ON DELETE SET NULL` is only a safety net.
- Nav: `Section(key="studies", path="/studies", label_key="tab_studies", group="career")`.
- Routes (session): `GET /studies` (active first, then paused/done; name, kind, progress bar, target date,
  days left), `POST /studies` (name, kind, key, target_date?), `GET /studies/{id}` (items open/done, domains),
  `POST /studies/{id}/status`. Unknown id → 404; bad status → 422.
- MCP: `upsert_track(key, name, kind, target_date=None, url=None, status=None, domains=None)` — idempotent by
  key; on an existing track `None` keeps the stored value, `""` clears `target_date`/`url`, `domains=[...]`
  replaces the list (`[]` clears). `list_tracks(status="active")`, `get_track(id)` (progress, domains, open
  items). `create_items` `DraftIn` and `update_item` gain `track_id: int | None`; in `update_item` `None` keeps,
  `0` clears (documented in the tool description); unknown id → ToolError.

## Contracts — S2

- Migration `010_track_study.sql`:
  `track_attempts(id, track_id, source, taken_at DATE NOT NULL, correct INT, total INT, scaled INT NULL,
  by_domain_json, notes NULL, created_at, UNIQUE(track_id, source))` — `by_domain_json` = `{"1": [1, 5]}`
  (correct, total). Valid: `0 ≤ correct ≤ total` everywhere; keys ⊆ the track's domain codes (any subset;
  per-domain sums are not checked against the total, since simulators often report % only).
  Attempts and errors both require a `certification` track.
  `track_errors(id, track_id, attempt_id NULL → track_attempts ON DELETE SET NULL, origin, task, skill NULL,
  scenario NULL, keywords NULL, chosen NULL, chosen_why NULL, correct_answer NULL, others_why NULL,
  error_type NULL CHECK IN ('knowledge','reading','trap'), rule, reviewed_at NULL, created_at)`.
  Required: `origin`, `task` (e.g. `4.2`, domain = text before the dot), `rule`. If the track has domains, the
  task's domain must be one of them (422/ToolError); with no domains, any task is accepted, grouped as written.
- Track page (certification): attempts table, newest last, total % and one CSS bar per domain; errors grouped
  by domain with counts by domain and by type; filter "not reviewed"; short add-error form (origin, task, rule);
  `POST /studies/{id}/errors`, `POST /studies/{id}/errors/{eid}/reviewed` (toggle), `POST /studies/{id}/attempts`.
- MCP: `add_attempt(track_id, source, taken_at, correct, total, by_domain, scaled=None, notes=None)` (same
  `source` again updates it), `list_attempts(track_id)`, `add_error(track_id, origin, task, rule, ...all
  optional fields, attempt_id=None)`, `update_error(id, ...)`, `list_errors(track_id, reviewed=None, task=None)`,
  `set_error_reviewed(id, reviewed=True)`. `get_track` adds latest attempt and error counts.

## Acceptance criteria (as tests)

- [ ] `test_migration_keeps_existing_items_without_track`
- [ ] `test_upsert_track_is_idempotent_by_key`; `test_upsert_track_replaces_domains`; `test_upsert_none_keeps_fields`
- [ ] `test_progress_counts_done_over_total`; `test_progress_none_without_items`
- [ ] `test_today_page_moves_track_items_to_study_block`; `test_next_item_ignores_track_items`;
  `test_calendar_still_lists_track_items`
- [ ] `test_create_items_with_unknown_track_id_fails`; `test_update_item_sets_and_clears_track` (`0` clears)
- [ ] `test_studies_require_session`; `test_studies_listed_under_career`; `test_bad_status_is_422`
- [ ] S2 `test_add_attempt_same_source_updates`; `test_attempt_rejects_unknown_domain_code`;
  `test_attempt_rejects_correct_above_total`
- [ ] S2 `test_add_error_requires_origin_task_rule`; `test_error_task_outside_domains_fails`;
  `test_attempts_and_errors_only_on_certification_tracks`
- [ ] S2 `test_error_counts_by_domain_and_type`; `test_mark_reviewed_toggles_and_filters`

## End-to-end check

Deployed S1: `upsert_track(key="MC", name="AWS MLA-C02", kind="certification", target_date="2027-01-08",
domains=[1..4 with 28/24/24/24])`, then `update_item(track_id)` on every `roadmap:MC:*` item and the exam
milestone (`roadmap:M4:milestone`) → Today shows them in Estudo; `/studies` shows MLA-C02 with done/total
matching those items. S2: `add_attempt(track_id, source="Diagnóstico 26/11", taken_at="2026-11-26", correct=12,
total=20, by_domain={"1":[1,5],"2":[4,5],"3":[5,5],"4":[2,5]})` and the 8 errors from the review session →
track page shows D1 20%, D3 100%, and 8 errors pending review.

## Risks and open questions

- Item ownership is by `track_id`, not `source_key` prefix: imports must pass it (the MCP instructions say so).
