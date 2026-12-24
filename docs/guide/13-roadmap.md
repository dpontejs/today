# 13 · Roadmap: steps in a sequence, closed with a note

## Concepts

- **A place is not a time.** Study items lived in `items`, which requires `due_at`. A plan without dates had to
  invent them, and the screen answered with a wall of "late". A step has a position and no date, so it gets its
  own table. This is high cohesion: things that change for different reasons live apart.
- **Single source of truth.** The checklist was in a markdown file and copied to the app a stage at a time. Two
  copies drift. Now the app owns the steps and the markdown keeps only the prose.
- **Retrieval practice.** Writing what you remember fixes more than rereading. That is why completing a step
  asks for a note, and why skipping it is an explicit choice that stays visible.
- **Declarative import.** `save_stage` receives the whole stage as it should be, not a list of changes. Sending
  it twice gives the same result, so a half-finished import is repaired by running it again.
- **Imports never destroy work.** Progress and notes are outside what an import can write. Leaving out a step
  that has either is an error, and the transaction saves nothing.

- **Plain forms are enough here.** Completing a step changes the whole page (next step, progress, done today),
  so a normal POST and redirect is less code than swapping four fragments, and it works without JavaScript.
- **Do not lose what someone typed.** A refused note comes back in the page. A note in progress is kept in
  `localStorage`, because a phone closes the app while the book is open. The server copy always wins.

## How to use it (MCP)

1. `save_stage(key="E1", title="…", position=1, steps=[{key, lane, kind, title, detail}, …])`, once per stage.
2. `get_roadmap()` gives the next step. `complete_step("esm-5", note="…")` closes it.
3. `export_notes()` returns files, and Claude writes them in the study repository. The app runs on a server and
   cannot reach the laptop, so it hands over the content instead of a path.

## Pitfalls

- The order of a step comes from its place in the list sent to `save_stage`. To reorder, send the stage again.
- To move a step, send it in the new stage first. Sending the old stage without it first would delete it if it
  is still untouched.

## Exercises

1. Why does `save_stage` compare the fields before updating, instead of always writing `updated_at`?
2. A step is done and its note is empty. What does that mean, and which column would you be tempted to add?

## Read next

*Fundamentals of Software Architecture* (Richards & Ford), the chapter on modularity: cohesion and coupling.
