# Visual identity: "Departure board"

Reminders are departures: each item has a time, a status (`NEXT`, `ON TIME`, `LATE`) and a gate it leaves
from. The screen reads like an airport board: dark ground, big condensed times, monospace text, one signal
color. No gradients, no cards with shadows, no emoji, no rounded "AI app" pastel.

## Tokens

| Token | Value | Use |
|-------|-------|-----|
| `--bg` | `#0E0F11` | page ground, text on accent/late pills |
| `--panel` | `#1A1C1F` | inputs, raised surfaces |
| `--rule` | `#2A2C30` | section rules, borders, empty progress cells |
| `--rule-soft` | `#24262A` | dashed row separators |
| `--ink` | `#EDE6D6` | main text |
| `--ink-2` | `#B9B4A8` | secondary text (upcoming rows) |
| `--muted` | `#8C8A84` | labels, captions (5.4:1 on `--bg`) |
| `--accent` | `#FFB000` | the next item, today's date, primary button, progress |
| `--late` | `#FF6A3D` | late label and pill (6.5:1 on `--bg`) |

Dark only in the MVP: it suits the lock-screen glance, and a light theme doubles the visual QA.

## Type

- **Display / times:** Barlow Condensed 700. Date numeral 84px, row times 26px, tabular.
- **Everything else:** JetBrains Mono 400/600/700. Body 14px, row titles 14px, labels 10–11px uppercase
  with `letter-spacing: 0.14–0.18em`.
- **Running text** (verdicts, gap notes, company summaries on Jobs/Projects): `--font-text`, the system
  sans-serif at 15–17px. Monospace stays for numbers, titles and labels; long prose in mono tired the eye.
- Self-hosted woff2 files in `static/fonts/` (no Google Fonts request at runtime, works offline).

## Layout

- Single column, 18px side gutter, sections separated by a 1px `--rule` line with label left, count right.
- Row = grid `62px | 1fr | auto` (time, title, status pill). Pills are square (no radius), 10px bold uppercase.
- Status vocabulary: `NEXT` (accent pill, first item due today), `ON TIME` (muted text), `LATE` (late pill),
  `DONE` (title struck through, muted).
- Milestone strip at the bottom: 21-cell bar (one per day), filled cells in accent.
- Capture bar pinned to the bottom: input + 52px square accent button (mic). Touch targets ≥ 44px.
- Navigation (`_nav.html`, areas declared in `today/nav.py`): four areas, `ROTINA · PROJETOS · ESTUDOS · VAGAS`.
  - Phone: bottom bar, 56px (`--nav-h`) plus `env(safe-area-inset-bottom)`, `--rule` line on top, active area in
    `--ink` with a 2px `--accent` top border. `HOJE · CALENDÁRIO · ANOTAÇÕES` are tabs at the top of the Rotina
    pages; the language switch is at the top right of every page.
  - The capture bar sticks right above the bottom bar (`bottom: calc(var(--nav-h) + safe area)`).
  - Desktop, exactly `@media (min-width: 900px)`: fixed 220px (`--nav-w`) left sidebar with the areas, the three
    Rotina pages indented under it, then a `--rule` line and the language switch; the current page gets a 2px
    `--accent` left border. `--nav-h` becomes 0 and `.board` grows to a 680px reading width.
- List + detail (`_split.html`): one column on the phone, where the detail replaces the list and shows
  `← VOLTAR`; two columns (2fr | 3fr) on desktop.
- Studies: the roadmap. The "Now" box (accent border) has the next step and its note; the place of a step in the
  stage takes the place of the departure time. Desktop: "Now" on the left, the stage on the right. No dates here.
- Projects: a tab per project with `+` at the end, a row of tag filters, then three columns. Desktop: columns fill
  the viewport and scroll on their own; the open card is a 440px panel on the right. Phone: columns are 86% wide and
  swipe sideways; the open card takes the whole screen.
- Tag chips are the one place with more colors: eight hues (`.tag-0` to `.tag-7`), always the same one for a tag.

## Icon and notifications

- Icon: a split-flap tile on `--bg` with an accent "t" cut by the flap line. Exported to 180/192/512px PNG
  and a maskable 512px variant.
- Notification title `HH:MM · <title>`, body with the milestone or note. The daily summary at 08:00 reads
  `<Weekday> · N today, M late`.

Reference mockups: the identity canvas (private link, kept by the author).
