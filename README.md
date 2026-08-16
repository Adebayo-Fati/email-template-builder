# email-template-builder

A config-driven engine that turns a report definition (YAML or JSON) into a
bulletproof, Outlook-safe HTML email — and hands you back the HTML as a
plain string. It never writes files itself; what you do with the returned
string (send it, save it, preview it) is up to you.

The design is a network-operations "telemetry brief": ink-slate header,
cool light body, monospace figures, a per-row cellular signal-bar glyph,
and a single accent colour that marks the #1 row. All of that is just the
*default* look — every colour lives in a `theme:` block you can override or
replace entirely per run. Nothing about the schema is telecom-specific;
`rows`/`columns` are generic enough for any ranked or itemized brief
(incidents, leaderboards, sales, uptime, whatever your rows represent).

## Two engines, one schema

This repo ships two rendering engines that both consume **the same config
schema** and expose **the same API** (`render`, `load_config`,
`ConfigError`):

- **`email_template_builder.fixed_engine`** — the header band (eyebrow /
  title / rule / subtitle) is packed into a single flowing table cell,
  with small spacer tables between each element.
- **`email_template_builder.freeform_engine`** — the same header elements
  each get their own table row instead, so they stack and reflow
  independently.

Honest disclosure: beyond that header-markup difference, the two engines
are functionally identical — same validation, same column `kind`s, same
badge/signal/metric/totals/summary logic, same CLI. There are two small
cosmetic differences (`freeform_engine` uses 14px horizontal cell padding
vs. 8px, and a 10px header label font vs. 11px). If your use case doesn't
care about how the header cell happens to be structured, either engine
works — pick `fixed_engine` for a slightly more compact header block, or
`freeform_engine` if you want each header line to occupy its own
independently-collapsing row. Everything else in this README applies to
both engines equally.

## Install

```bash
pip install -e .
```

Requires Python 3.10+. The only runtime dependency is `pyyaml` (needed to
parse `.yaml`/`.yml` configs; `.json` configs work without it).

## Quick start

```python
from email_template_builder.fixed_engine import render, load_config

html = render(load_config("examples/fixed/config.example.yaml"))
# html is a complete, self-contained <!DOCTYPE html> string — send it,
# write it to a file, whatever you need.
```

Or with a config you already have as a dict, and the free-form engine:

```python
from email_template_builder.freeform_engine import render

html = render({
    "columns": [
        {"field": "rank", "label": "#", "kind": "rank", "width": 34},
        {"field": "name", "label": "Name", "kind": "text"},
        {"field": "score", "label": "Score", "kind": "metric", "format": "percent:1"},
    ],
    "rows": [
        {"name": "Example One", "score": 99.9},
        {"name": "Example Two", "score": 99.5},
    ],
})
```

Both modules are also runnable as a CLI, which prints HTML to stdout and
never writes a file:

```bash
python -m email_template_builder.fixed_engine examples/fixed/config.example.yaml > out.html
python -m email_template_builder.freeform_engine examples/freeform/config.example.yaml > out.html
```

See [`examples/fixed/config.example.yaml`](examples/fixed/config.example.yaml)
and [`examples/freeform/config.example.yaml`](examples/freeform/config.example.yaml)
for full worked examples (with matching pre-rendered `out.html` files
alongside them) — all data in both is fabricated for demonstration.

## Hard rules

1. `columns` and `rows` are **required**; everything else is optional.
2. Each `rows` entry is keyed by the column `field` names (order inside a
   row doesn't matter). Positional lists work too, but keyed objects are
   safer — use them.
3. Numbers must be **numbers**, not strings (`99.98`, not `"99.98"`).
   Formats, totals, and signal bars only work on real numbers.
4. `intro` is the only field that renders `**bold**`. Everything else is
   plain text.
5. One header, one intro, one table per email.

## Column `kind` (the visual style of a column)

| kind | renders as | typical use |
|------|------------|-------------|
| `text` | sans-serif name | the entity (district, site, region, product...) |
| `rank` | auto `01, 02, …`; #1 in accent | position. **Omit `field`** — it auto-numbers by row order, so rows must already be sorted. |
| `metric` | large bold monospace figure | the headline number |
| `num` | monospace figure (add `muted: true` to dim) | secondary numbers |
| `badge` | small outlined tag | a category (e.g. 2G/3G/4G/5G, or any short label) |
| `signal` | cellular signal-bar glyph (1–4 bars) | visualises a 0–100 metric; point its `field` at that metric |

Defaults: `rank` left, `signal` center, `metric`/`num`/formatted right,
others left. Override with `align: left|right|center`.

## Schema

```yaml
report:                       # optional
  eyebrow:   "..."            # small accent label above the title
  title:     "..."            # headline (defaults to "Report")
  subtitle:  "..."            # monospace line under the title; supports {vars}
  recipient: "Alex"           # "Dear Alex,"; omit to skip greeting
  intro:     "..."            # one paragraph; supports **bold** and {vars}
  footnotes: ["* ...", ...]   # small monospace notes under the table
  footer:    ["...", "..."]   # footer lines next to the accent mark

columns:                      # REQUIRED; order here = column order
  - { field: avail, label: "Availability", kind: metric, format: "percent:2", width: 96 }

rows:                         # REQUIRED; pre-sorted (rank numbers follow row order)
  - { district: "Example District", tech: "4G", avail: 99.98, recs: 7240 }

totals:                       # optional summary row
  label_field: district
  label: "Aggregate"
  sum: [recs]

summary:                      # optional closing panel at the bottom
  title: "Summary"            # panel heading (defaults to "Summary")
  text: "..."                 # narrative; supports **bold** and {vars}
  stats:                      # optional callouts, shown side by side
    - { value: "99.75%", label: "Avg availability" }
    - { value: "2 / 10", label: "At full signal" }

vars:                         # optional; reference as {name} in title/subtitle/intro/footer
  period_start: "02 Aug 2026" # {today} is always available
  period_end:   "14 Aug 2026"

theme:                        # optional — fully user-customizable; shown here
                               # is just one neutral starting palette
  ink:       "#1f2937"        # header band + header/totals rules
  on_header: "#e6f4f1"        # eyebrow + title rule colour ON the header band
  signal:    "#0e8f7d"        # body accent: #1 marker, signal bars, footer mark
  paper:     "#f7f9f9"        # card colour  ·  ground: "#eef1f2" page backdrop
  text:      "#1c2528"        # body ink     ·  muted: "#68757a" secondary labels
```

> **Re-tinting:** `ink` colours the header band and the header/totals rules;
> `signal` colours the body accents (rank #1, signal bars, footer mark). When
> the header band is dark/saturated, set `on_header` to a light colour so the
> eyebrow and title rule stay legible. To recolour tags, set a `palette`
> on the badge column. `theme` is entirely optional — omit any key to fall
> back to the built-in default, or override every key for a completely
> different look.

## Formats (the `format` value on a column)

- `thousands` → `7875` → `7,875`
- `percent` → `99.9` → `99.9%`  ·  `percent:2` → `99.90%`
- `decimal` → `3.5` → `3.50`  ·  `decimal:1` → `3.5`
- omit → value shown as-is

## Signal column

- Set `kind: signal` and point `field` at a 0–100 metric (often the same
  field as your `metric` column).
- Bars light up by threshold. Defaults: `< 99.5` = 1 bar, `≥ 99.5` = 2,
  `≥ 99.8` = 3, `≥ 99.95` = 4.
- Override thresholds per column: `thresholds: [99.0, 99.6, 99.9]` (three
  numbers → up to 4 bars).
- Filled bars are colour-coded by strength — weak → full. Override
  globally in `theme`: `signal_scale: ["#d23b3b", "#e0852e", "#7fa830", "#2e9e5b"]`
  (four colours, weak → full).

## Badges

- `kind: badge`. A small default palette (`2G`/`3G`/`4G`/`5G`) ships as a
  fallback; unknown values get auto-assigned a colour.
- Override per column: `palette: { Premium: "#2f6bff", Standard: "#6b7a87" }`.

## Summary panel (the closing readout)

- Add an optional `summary` block to end the brief with the analysis
  takeaway.
- `text` is the narrative (supports `**bold**` and `{vars}`). `stats` is
  an optional row of `{ value, label }` callouts.
- **You compute the values.** The engine does not derive them — read them
  off the same data you put in `rows` (e.g. average of the metric, count
  at full signal, total of a column). Keep them consistent with the table
  and any `totals` row.

## Minimal valid config

```json
{
  "columns": [
    { "field": "rank", "label": "#", "kind": "rank", "width": 34 },
    { "field": "name", "label": "Name", "kind": "text" },
    { "field": "score", "label": "Score", "kind": "metric", "format": "percent:1" }
  ],
  "rows": [
    { "name": "Example One", "score": 99.9 },
    { "name": "Example Two", "score": 99.5 }
  ]
}
```

## If the engine reports an error

It raises `ConfigError` (and the CLI prints `CONFIG ERROR: <message>` to
stderr). Fix the config and regenerate. Common ones:

- *"non-empty `columns` list"* → add `columns`.
- *"a `rows` list"* → add `rows` (may be `[]`).
- *"needs a `field` (only kind: rank may omit it)"* → every non-rank
  column needs `field`.
- *"totals.sum references unknown column field 'X'"* → `X` must match a
  column `field`.

## Checklist before you render

- [ ] `columns` present (each has `label`; each non-`rank` has `field`).
- [ ] `rows` present, keyed by the column `field` names, **pre-sorted**
      for ranking.
- [ ] Numbers are numbers, not strings.
- [ ] A `signal` column points at a numeric 0–100 field.
- [ ] Any `{placeholder}` has a matching key in `vars` (or is `{today}`).
- [ ] No raw HTML anywhere (use `**bold**` only, only in `intro`).

## Repository layout

```
src/email_template_builder/
  __init__.py         # re-exports both engines
  fixed_engine.py      # header packed into one flowing cell
  freeform_engine.py   # header rows stack independently
examples/
  fixed/config.example.yaml, out.html
  freeform/config.example.yaml, out.html
```

## License

MIT — see [LICENSE](LICENSE).
