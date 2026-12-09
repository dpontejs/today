# 07 · Adaptive navigation: one list of sections, two layouts

## Concepts

- **Areas as data.** `today/nav.py` declares `AREAS`, a list of `Section(path, label_key, also, tabs)`. A Jinja
  context processor (`nav_context`) hands every template the areas, each with "is this the current one?", worked
  out from the request path. A new area adds one entry; no route changes. The bottom bar has room for four: a
  new page should first be a tab of an area that exists.
- **Mobile-first CSS.** The base rules describe the phone: `.nav` is `position: fixed; bottom: 0`. One
  `@media (min-width: 900px)` block turns the same markup into a left sidebar. Writing the small screen first
  means the phone never downloads rules it has to undo, and the desktop block reads as a list of differences.
- **A custom property as a switch.** `--nav-h` is 56px on the phone and `0px` inside the media query. The
  board's bottom padding and the capture bar's `bottom` are written once as `calc(var(--nav-h) + …)`, so they
  are right in both layouts without duplicated rules.
- **Safe areas.** With `viewport-fit=cover`, an installed iPhone PWA draws under the home indicator.
  `env(safe-area-inset-bottom)` is that strip's height (0 elsewhere); the bar adds it to its height and
  padding, so links stay tappable and the background still reaches the edge.
- **Areas, then tabs (feature 12).** The first version grouped pages as "routine" and "career" and folded the
  second under MORE, so half the app was one tap further away. Grouping by what I am doing (routine, projects,
  studies, jobs) puts everything one tap away and leaves the pages of one area as tabs. The tabs are rendered
  twice, in the sidebar and at the top of the page, and CSS shows one of them.
- **No hx-boost on navigation between areas.** A boosted link swaps only the body, so the scripts in the next
  page's head never load: Today opened from Projects had no microphone. Inside an area boost is fine.
- **List + detail.** `_split.html` exposes `list` and `detail` blocks. It renders the detail into a variable
  first (`self.detail()`) to know whether there is one: if so, the root gets `split-has-detail` and the phone
  shows only the detail with a back link; desktop shows both columns.

## Exercises

1. Turn Jobs into an area with two tabs (to review, applied). What changes in `nav.py`, and which tests in
   `tests/test_nav.py` fail first?
2. `is_active` uses a path prefix. Write a test for `/calendarx` (should not highlight Calendar) and decide
   whether the current code passes it.

## Read next

- *Responsive Web Design* (Ethan Marcotte), ch. 1 "Our Responsive Web" and ch. 4 "Media Queries": why one
  document with fluid rules beats separate mobile and desktop sites.
