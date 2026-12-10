# 12 · Compartments: routine, projects, studies and jobs stop mixing

- **Date:** 2026-12-09
- **Status:** C1 delivered (PR #26) · C2 delivered (PR #27) · C3 delivered (PR #28) · C4 delivered (PR #30; replaces the screen, the stages and the card tools of C2) · C5 delivered (PR #32)
- **Depends on:** [10](10-projects.md), [11](11-studies.md) (replaces its "Estudo" block on Today)
- **Slices:** C1 studies leave the routine · C2 project boards · C3 navigation · C4 board with tabs and tags (one PR each, in this order)

## Goal

Each area lives in its own place. Studies are something I follow by opening the site, never a reminder. What I
notice in a project (personal or work) goes to that project's board instead of one long note, and the board
shows what comes next.

## Out of scope

Dates, reminders or assignees on cards; sync with GitHub/GitLab;
automatic conversion of notes (paste the list into the board, or ask Claude through MCP).

## Approaches

Cards storage: **own table** (chosen; bounded context: a card cannot leak into reminders) · `items` with an
optional date (a dated card would show on Today, but every query must filter, which is how studies leaked) ·
GitHub/GitLab issues (next to the code, but two services and slow capture).
Board shape: **triage → next actions → done** (chosen) · to do / doing / done (tight on the phone, little gain
for one person).

## Contracts — C1 studies leave the routine

- Any item with a `track_id` is a study item, no exceptions (exam day included).
- `build_today` ignores study items, so Today, the 08:00 summary, the badge and MCP `list_items` do too. The
  "Estudo" block is removed. The calendar ignores them as well.
- `deliver_due` marks reminders of study items as handled without sending (as it does for done items), so the
  reminders already stored stay silent. MCP `create_items` with `track_id` stores no reminders.
- `/studies/{id}` lists items with `_row.html`: they can be **completed and reopened there** (today the page is
  read-only and the only check buttons are on Today and Calendar).
- MCP descriptions say that study items are read with `get_track`.

## Contracts — C2 project boards

- Migration `011_project_cards.sql`: `project_cards(id, project_id → projects ON DELETE CASCADE, body TEXT NOT
  NULL, stage CHECK IN ('inbox','next','done') DEFAULT 'inbox', position INTEGER NOT NULL, created_at,
  updated_at)`. New cards and cards that change stage go to the end of the stage.
- A project can be created with only a name: status `active`, no evaluation. Work is a project like that. With
  an idea, it is evaluated as today. The evaluation moves into a `<details>` below the board, open while the project is an idea.
- `POST /projects/{id}/cards` (textarea: one card per non-empty line, leading `-`, `*` or `•` removed; at most
  100 lines, 500 characters each; one bad line rejects all and keeps the draft),
  `POST /projects/{id}/cards/{cid}` (edit body), `…/move` (stage), `…/up` (swap with the previous one),
  `…/delete`. A card of another project → 404; bad stage → 422.
- Columns ANOTADO · PRÓXIMOS · FEITO side by side on desktop, stacked on the phone.
- MCP, new: `create_project(name, idea_md="", repo_url=None)` (never evaluates), `add_cards(project_id, bodies,
  stage="inbox")`, `update_card(id, body=None, stage=None, position=None)`, `delete_card(id)`, `list_notes`,
  `create_note`, `update_note`, `delete_note`. `get_project` gains `cards`.

## Contracts — C3 navigation

- Four areas always visible, in the phone bar and the sidebar: ROTINA · PROJETOS · ESTUDOS · VAGAS. MORE goes away.
- Today, Calendar and Notes are tabs inside Rotina; `/` stays Today and no URL changes. The sidebar shows the
  three under ROTINA. The language switch stays reachable from every page.

## Contracts — C4 board with tabs and tags

- `/projects` opens the first open project. Every page of the area has one tab per open project and `+` at the end
  (`/projects/new`, which also lists the closed ones). Idea evaluation, status and deletion (with its
  cards, after a confirmation; also MCP `delete_project`) live in `/projects/{id}/about`.
- Columns `backlog` · `doing` · `done`. Cards have `title`, `description` and free tags (`card_tags`: lowercase,
  without `#`, up to 10 per card), chosen over a managed list of labels because one person and Claude create them
  while working. `?tag=` filters the board and every action keeps the filter.
- A card created or moved without a place goes to the top. Dragging sends `POST …/move` with `stage` and `after`
  (the card above, 0 = top), which is right even with the board filtered. Saving an open card writes only the fields
  that were edited, so it never undoes what Claude changed meanwhile. On the phone the open card has one button
  per column. `GET …/cards/{cid}` is the board with the card open.
- Migration 012: cards 1 to 84 (copied from notes) become `done`; "Medidor:" and "Prancheta:" become tags.
- MCP: `add_cards(project_id, cards=[{title, description, tags}], stage)`, `update_card(id, title, description, tags,
  stage, position)`; `get_project` gains `tags`. `repo_url` tells Claude which board belongs to a repository.

## Contracts — C5 filter by date

- `project_cards.stage_at`: when the card entered its current column (created, started or finished). Shown on the
  card, returned by MCP. Chosen over `created_at` (does not say what was done on a day) and over a log of every
  change (one more table and a harder screen). Existing cards start with their last change.
- `?from=&to=`, days in the owner's time zone, both included, combined with `tag`. Only `from`: that one day. Only
  `to`: up to that day. Reversed: swapped. Not a date: ignored.
- A card added while the filter leaves today out clears the dates, so that it shows up.
- MCP has what the board has: `get_project(id, stage, tag, date_from, date_to)` filters like the screen,
  `update_cards(ids, stage, date, add_tags, remove_tags)` changes many at once, and `date` in the card tools sets
  `stage_at` (a day or a local time, never in the future) to record something after the fact.
- Migration 014: ids of projects and cards are never reused after a deletion.

## Acceptance criteria (as tests)

- [ ] C1 `test_today_page_has_no_study_items` (late, today, next and done); `test_calendar_ignores_study_items`
- [ ] C1 `test_study_reminder_marked_without_sending`; `test_badge_and_summary_ignore_study_items`
- [ ] C1 `test_study_item_completed_and_reopened_from_track_page`
- [ ] C1 `test_mcp_list_items_ignores_study_items`; `test_mcp_study_item_created_without_reminders`
- [ ] C2 `test_project_with_only_a_name_is_active_and_not_evaluated`
- [ ] C2 `test_pasted_list_becomes_one_card_per_line`; `test_bad_line_keeps_draft_and_creates_nothing`
- [ ] C2 `test_moved_card_goes_to_end_of_stage`; `test_card_up_swaps_with_previous`
- [ ] C2 `test_card_of_another_project_is_404`; `test_cards_require_session`
- [ ] C2 `test_mcp_creates_project_and_cards`; `test_mcp_notes_roundtrip`
- [ ] C3 `test_four_areas_on_every_page`; `test_routine_tabs_only_inside_routine`
- [ ] C4 `test_one_tab_per_open_project_and_plus_at_the_end`; `test_filter_by_tag_survives_every_action`
- [ ] C4 `test_dragged_card_goes_below_the_one_above_it`; `test_edit_card_and_move_it_with_the_column_buttons`
- [ ] C4 `test_migration_turns_copied_notes_into_done_cards_with_tags`; `test_mcp_creates_project_and_cards`
- [ ] C4 in the browser: drag, failed move, drafts, filter, phone (`tests/browser/test_layout.py`)
- [ ] C2, C3 new pages covered by `tests/browser/test_layout.py` (no sideways overflow, phone and desktop)

## End-to-end check

Deployed C1: Today shows no `MLA-C02` item and no study push arrives at 19:00; an item completed in `/studies/1`
moves the progress bar. C2: paste the Pathotech note into its board → one card per bullet.

## Risks

- The exam (2027-01-08) and its booking get no notification at all. If one is wanted, it is a separate reminder
  without a track.
