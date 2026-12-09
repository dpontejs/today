# 12 · Studies: tracks that own their items

## Concepts

- **Ownership as a column, not a convention.** Study items used to be recognized by their `source_key` prefix
  (`roadmap:MC:*`). That works until one item is created by hand or by a different import. A nullable
  `items.track_id` makes ownership explicit, and everything else (the routine views, progress, the track page)
  reads that one column. `ON DELETE SET NULL` is a safety net only: the app never deletes tracks, it moves
  them to `dropped`.
- **Filter at the source, not in each view.** At first only the Today route split items by `track_id`, so study
  items still leaked into the push, the 08:00 summary, the badge and the calendar. Now `build_today` and the
  calendar query leave them out, `deliver_due` never sends their reminders, and the track page is the only place
  that lists and completes them (feature 12).
- **Idempotent upsert by a human key.** `upsert_track(key="MC", …)` can be run again from any Claude session
  without creating duplicates. On an existing track `None` means "keep", `""` clears a text field and
  `domains` replaces the list. The same call is safe to repeat after a partial import.
- **`0` as "clear" when `None` already means "keep".** In `update_item` every argument defaults to `None` =
  untouched, so taking an item out of its track uses `track_id=0`. The tool description says so; IDs start at
  1, so `0` is never a real track.
- **Validate the whole batch before writing.** `create_items` checks every `track_id` first, so one bad id fails
  the call instead of importing half a study plan.

## How to use it (MCP)

1. `upsert_track(key="MC", name="AWS MLA-C02", kind="certification", target_date="2027-01-08",
   domains=[{"code": "1", "name": "Data Preparation", "weight": 28}, …])`.
2. New items: `create_items([{…, "track_id": <id>}])`. Existing ones: `update_item(id, track_id=<id>)`.
3. `get_track(id)` gives progress and open items; the Studies tab shows the same with bars.

## S2: practice exams and the error notebook

- **Upsert by a natural key, again.** An attempt is unique per `(track_id, source)`, so re-sending
  "Official Pretest" with corrected numbers updates it instead of adding a second point to the trend.
- **Validate the merged record.** `update_error` merges the changes into the stored error and runs the same
  checks as `add_error` (required fields, task inside the track's domains, `error_type`). One validation path,
  no way to edit an error into a state that could not have been created.
- **Store what you group by.** The error's `domain` is derived from `task` on every write and kept as a
  column, so grouping and counting stay in SQL and the page needs no parsing.
- **Partial scores are normal.** Simulators often report only some domains, so `by_domain` may cover any
  subset of the track's domains and the per-domain totals are not forced to add up to the overall total.

MCP: `add_attempt(track_id, source, taken_at, correct, total, by_domain={"1": [1, 5]})`,
`add_error(track_id, origin, task, rule, chosen=…, correct_answer=…, others_why=…, error_type="trap")`,
`list_errors(track_id, reviewed=False)` for the week before the exam, `set_error_reviewed(id)`.

## Pitfalls

- The migration runner splits SQL on `;`, including inside comments: keep semicolons out of `--` lines.
- Test modules need unique basenames across `tests/` folders (`test_study_routes.py`, not `test_routes.py`).

## Exercises

1. Show, on the track page, the next three open items with their notes.
2. Find every query that reads `items` and say which area (routine or studies) each one belongs to.

## Read next

*Software Architecture: The Hard Parts* (Ford, Richards, Sadalage, Dehghani), the chapter on data ownership:
who owns a row when two features (items and studies) read it, and why a single writer keeps the rules simple.
