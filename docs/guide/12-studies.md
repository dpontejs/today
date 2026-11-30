# 12 · Studies: tracks that own their items

## Concepts

- **Ownership as a column, not a convention.** Study items used to be recognized by their `source_key` prefix
  (`roadmap:MC:*`). That works until one item is created by hand or by a different import. A nullable
  `items.track_id` makes ownership explicit, and everything else (the Estudo block, progress, the track page)
  reads that one column. `ON DELETE SET NULL` is a safety net only: the app never deletes tracks, it moves
  them to `dropped`.
- **One builder, two views.** `build_today` still returns every open item, so MCP `list_items`, push reminders
  and the calendar did not change. Only the Today route partitions the buckets by `track_id`. The one rule that
  moved into `build_today` is `next_item_id`, which now skips study items so the highlighted "next" is always
  in the main list.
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

## Pitfalls

- The migration runner splits SQL on `;`, including inside comments: keep semicolons out of `--` lines.
- Test modules need unique basenames across `tests/` folders (`test_study_routes.py`, not `test_routes.py`).

## Exercises

1. Show, on the track page, the next three open items with their reminders.
2. Add `paused` tracks' items to the main lists instead of the Estudo block (a paused study is not a goal today).

## Read next

*Software Architecture: The Hard Parts* (Ford, Richards, Sadalage, Dehghani), the chapter on data ownership:
who owns a row when two features (items and studies) read it, and why a single writer keeps the rules simple.
