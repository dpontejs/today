# 13 · Roadmap: one ordered list of steps, no dates, each closed with a written note

- **Date:** 2026-12-24
- **Status:** delivered (R1 PR #34 · R2 PR #35 · R3 lives outside this repo: `career-roadmap` protocol and the `revisar-estudos` skill)
- **ADRs:** —
- **Slices:** R1 model + MCP · R2 the "Now" screen · R3 cleanup, protocol and interview review (one PR each)

## Goal

Open Studies and know the next step, do as many as fit in the day, and leave each one with a short text in my
own words (retrieval practice) that I can reread before an interview. Study items need a `due_at` today, so a
plan without dates shows up as a wall of "late".

## Out of scope

Daily goals, streaks, time estimates, study notifications, spaced repetition. Tracks stay for certifications
(practice exams and error notebook, feature 11).

## Decisions

- **Steps are not items.** An item has a time and reminders, a step has a place in a sequence. Sharing a table
  would make `due_at` optional for every routine query. Same reasoning as project cards (feature 12).
- **One sequence.** The lane (`eng`, `ml`) is a label. The order is stage position, then step position, and
  the next step is the first open one. Any other step can be completed at any time.
- **The database owns the checklist.** `career-roadmap/ROADMAP.md` keeps the prose (why, rules).
- **The note lives in the step.** A step that is done with an empty note is a step whose note was skipped.

## Contracts — R1

- Migration `015_roadmap.sql`: `roadmap_stages(key PK, title, position)`;
  `roadmap_steps(key PK, stage_key → roadmap_stages, position, lane CHECK IN ('eng','ml'), kind CHECK IN
  ('reading','course','review','deliverable'), title, detail, note_md, done_at NULL, created_at, updated_at)`.
- MCP:
  - `save_stage(key, title, position, steps)`: `steps` is the whole stage, in order. Idempotent. Never changes
    `done_at` or the note. A step sent in another stage moves there. An open step without a note that is
    missing from the list is removed. A missing step that is done or has a note is an error, nothing is saved.
  - `get_roadmap(stage=None)`: every stage with done/total, the next step, and the steps of `stage` (default:
    the stage of the next step).
  - `complete_step(key, note="", skip_note=False)`: needs a note or `skip_note`. On a done step a new note
    replaces the old one and `done_at` stays.
  - `reopen_step(key)`: the note stays.
  - `export_notes(stage=None)`: `[{path: "notas/E1/esm-5.md", content}]`, for Claude to write in the repo.

## Contracts — R2

- `/studies` opens on the roadmap: "Now" (next step and its note field), the current stage as one list, the
  following stages collapsed, finished stages with their notes, and what was done today. Plain forms, no htmx.
- What is being typed in a note is kept in `localStorage` until the server has it.
- `POST /studies/steps/{key}/done` (`note`, `skip_note`), `POST /studies/steps/{key}/reopen`. The list of
  tracks moves to `/studies/tracks`, with the form and the dropped ones folded.

## Acceptance criteria (as tests)

- [ ] `test_next_step_follows_stage_then_position`; `test_completing_out_of_order_keeps_the_next_step`
- [ ] `test_save_stage_twice_changes_nothing`; `test_save_stage_keeps_progress_and_notes`
- [ ] `test_save_stage_moves_a_step_from_another_stage`; `test_save_stage_removes_only_untouched_steps`
- [ ] `test_complete_needs_a_note_or_an_explicit_skip`; `test_note_can_be_written_after_a_skip`
- [ ] `test_reopen_keeps_the_note`; `test_export_has_one_file_per_note`
- [ ] `test_roadmap_tools_over_mcp`
- [ ] R2 `test_now_shows_the_next_step_without_dates`; `test_empty_note_is_422_and_skip_is_explicit`;
  `test_refused_note_keeps_the_text`; `test_done_today_uses_the_local_day`; `test_reopen_from_the_page_keeps_the_note`
- [ ] R2 browser: `test_step_note_survives_closing_the_app_until_it_is_saved`; no sideways overflow

## End-to-end check

Import the 14 stages with `save_stage`, twice: the second time `get_roadmap` returns the same thing. Complete one
step with a note, export, and find the file in `career-roadmap/notas/`.

## Risks and open questions

- The writing may feel heavy. The skip is one tap and visible, so the history shows whether the habit holds.
