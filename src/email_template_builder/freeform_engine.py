#!/usr/bin/env python3
"""
freeform_engine.py  --  the sealed "telemetry brief" report-email engine (free-form-layout mode).
Treat this module as sealed: configs change, this file doesn't.

What it does
------------
Given a config (YAML or JSON, as a file path or an already-loaded dict),
it RETURNS a bulletproof, Outlook-safe HTML email as a string. It never
writes a file. All content lives in the config — this engine never changes.

    python -m email_template_builder.freeform_engine config.yaml   # CLI, prints HTML to stdout

    from email_template_builder.freeform_engine import render, load_config
    html = render(config_dict)                 # config already a dict
    html = render(load_config(path))           # config in a file

Design: a network-operations "telemetry brief". Ink-slate header, cool light
ground, a single accent colour that marks the leader and fills the per-row
cellular signal glyph. Monospace figures, grotesque headline. See README.md
for the full config schema. The default theme shown here is just a starting
point — every colour in `theme:` is user-overridable per run.

Layout note: this variant renders the header band (eyebrow / title / rule /
subtitle) as independent stacked table rows instead of inline spans joined
by spacer tables, so each optional line reflows on its own rather than
sharing one flowing cell. Cell padding and header font-size also differ
slightly from the fixed-layout engine. Everything else — the config schema,
column kinds, validation, and API — is identical.

Rendering architecture: a CLASS-BASED CSS model. All shared cell typography
and shell styling live once in a <style> block in <head>; each <td>/<span>
carries only a short class name (plus, where genuinely per-cell, one inline
colour). This keeps the emitted HTML small — the previous version repeated a
full inline style string on every cell, which made large tables enormous.
The rendered output is visually identical to that older inline version.
"""

import sys
import os
import re
import json
from html import escape
from datetime import date

try:
    import yaml  # optional; only needed for .yaml/.yml configs
except ImportError:
    yaml = None


# ---------------------------------------------------------------------------
# Theme — the "telemetry" palette. Override any key via the config `theme:`.
# ---------------------------------------------------------------------------
DEFAULT_THEME = {
    "ink":        "#15212B",   # header band + primary structure
    "ink2":       "#1b2d3d",   # header gradient end (Outlook ignores -> solid ink)
    "paper":      "#ffffff",   # the card
    "ground":     "#eef2f4",   # cool page backdrop
    "signal":     "#2f6bff",   # the ONE accent: leader, filled bars, rules, mark
    "track":      "#dce3e8",   # unfilled signal-bar segment
    "hairline":   "#e6ebee",   # cool row dividers / card border
    "text":       "#1d2a35",   # body ink text
    "muted":      "#6b7a87",   # secondary text / labels / captions
    "subtle":     "#9fb1c0",   # muted text on the dark header
    "leader_bg":  "#f1f5ff",   # faint crown tint on the #1 row
    "panel":      "#f4f1ea",   # summary panel background
    "mono":       "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace",
    "sans":       "'Helvetica Neue', Helvetica, Arial, sans-serif",
}

# Outlined tech tags. Cool, restrained; color is the border + text colour.
DEFAULT_BADGES = {"2G": "#6b7a87", "3G": "#1e9e8a", "4G": "#2f6bff", "5G": "#6b57d6"}
FALLBACK_BADGES = ["#1e9e8a", "#2f6bff", "#6b57d6", "#6b7a87", "#c2546b", "#b8862f"]

# Signal glyph: value >= each threshold lights one more bar (1..4 bars).
DEFAULT_THRESHOLDS = [99.5, 99.8, 99.95]
BAR_HEIGHTS = [7, 10, 13, 16]
# Filled-bar colour by level (1..4): red when weak -> green when full.
# Override via theme: signal_scale: ["#d23b3b", "#e0852e", "#7fa830", "#2e9e5b"]
SIGNAL_SCALE = ["#d23b3b", "#e0852e", "#7fa830", "#2e9e5b"]


class ConfigError(Exception):
    """Raised with a clear, agent-readable message when the config is wrong."""


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def load_config(path):
    if not os.path.exists(path):
        raise ConfigError(f"Config file not found: {path}")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        return json.loads(text)
    if ext in (".yaml", ".yml"):
        if yaml is None:
            raise ConfigError("Config is YAML but PyYAML isn't installed. "
                              "Run `pip install pyyaml`, or use a .json config.")
        return yaml.safe_load(text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        if yaml is None:
            raise ConfigError(f"Could not parse {path} as JSON and PyYAML is unavailable.")
        return yaml.safe_load(text)


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------
def substitute(text, variables):
    if not isinstance(text, str):
        return text
    return re.sub(r"\{(\w+)\}",
                  lambda m: str(variables[m.group(1)]) if m.group(1) in variables else m.group(0),
                  text)


def plain(text, variables):
    return escape(substitute(str(text), variables))


def rich(text, variables):
    out = escape(substitute(str(text), variables))
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    return out.replace("\n", "<br>")


def fmt_value(value, spec):
    if not spec:
        return str(value)
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if spec == "thousands":
        return f"{int(num):,}" if num == int(num) else f"{num:,}"
    if spec.startswith("percent"):
        dec = int(spec.split(":")[1]) if ":" in spec else 1
        return f"{num:.{dec}f}%"
    if spec.startswith("decimal"):
        dec = int(spec.split(":")[1]) if ":" in spec else 2
        return f"{num:,.{dec}f}"
    return str(value)


def cell_value(row, column, idx):
    if isinstance(row, dict):
        return row.get(column.get("field", ""), "")
    if isinstance(row, (list, tuple)):
        return row[idx] if idx < len(row) else ""
    raise ConfigError(f"Each row must be a dict or a list, got: {type(row).__name__}")


def default_align(col):
    kind = col.get("kind", "text")
    if kind == "rank":
        return "left"
    if kind == "signal":
        return "center"
    if kind in ("metric", "num"):
        return "right"
    if col.get("format"):  # any numeric format -> right-align
        return "right"
    return "left"


# ---------------------------------------------------------------------------
# Cell-content builders — class-based (each returns the inner HTML of a <td>)
# ---------------------------------------------------------------------------
def rank_content(n):
    cls = "rank top" if n == 1 else "rank"
    return f'<span class="{cls}">{n:02d}</span>'


def badge_content(value, color, align, cls=""):
    # Only the per-badge colour stays inline; .pill carries the shared typography.
    # `cls` is the colour-pinning class used by the dark-mode overrides.
    pill_cls = f"pill {cls}" if cls else "pill"
    return (f'<table role="presentation" border="0" cellpadding="0" cellspacing="0" align="{align}">'
            f'<tr><td class="{pill_cls}" style="border-color:{color};color:{color};">'
            f'{escape(str(value))}</td></tr></table>')


def metric_content(shown):
    return f'<span class="met">{shown}</span>'


def num_content(shown, muted):
    return f'<span class="{"num dim" if muted else "num"}">{shown}</span>'


def text_content(shown):
    return f'<span class="txt">{shown}</span>'


def signal_content(theme, value, thresholds):
    scale = theme.get("signal_scale", SIGNAL_SCALE)
    try:
        num = float(value)
        filled = 1 + sum(1 for t in thresholds if num >= t)
    except (TypeError, ValueError):
        filled = 0
    filled = max(0, min(4, filled))
    fill_color = scale[filled - 1] if filled >= 1 else theme["track"]
    bars = []
    for i in range(4):
        h = BAR_HEIGHTS[i]
        filled_bar = i < filled
        c = fill_color if filled_bar else theme["track"]
        cls = f"sl{filled - 1}" if filled_bar else "slt"  # colour-pinning class for dark mode
        bars.append(
            f'<td width="4" height="{h}" valign="bottom" bgcolor="{c}" class="{cls}" '
            f'style="width:4px;height:{h}px;background-color:{c};font-size:0;line-height:0;">&nbsp;</td>'
        )
        if i < 3:
            bars.append('<td width="3" style="width:3px;font-size:0;line-height:0;">&nbsp;</td>')
    return ('<table role="presentation" border="0" cellpadding="0" cellspacing="0" align="center" '
            'style="margin:0 auto;"><tr style="height:16px;">' + "".join(bars) + "</tr></table>")


# ---------------------------------------------------------------------------
# Class-name builders — replace the old inline <td> style strings
# ---------------------------------------------------------------------------
def _cls(*parts):
    return " ".join(p for p in parts if p)


def header_cell_classes(align, first, last):
    return _cls("hcell",
                "bfirst" if first else "",
                "blast" if last else "",
                "r" if align == "right" else ("c" if align == "center" else ""))


def body_cell_classes(align, first, last, leader, last_row, bold_top=False):
    return _cls("bcell",
                "bfirst" if first else "",
                "blast" if last else "",
                "lcell" if leader else "",
                "tot-top" if bold_top else ("no-bdr" if last_row else ""),
                "r" if align == "right" else ("c" if align == "center" else ""))


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def validate(cfg):
    if not isinstance(cfg, dict):
        raise ConfigError("Top level of the config must be a mapping/object.")
    if not cfg.get("columns"):
        raise ConfigError("Config must include a non-empty `columns` list.")
    if "rows" not in cfg:
        raise ConfigError("Config must include a `rows` list (it can be empty).")
    for i, col in enumerate(cfg["columns"]):
        if not isinstance(col, dict) or "label" not in col:
            raise ConfigError(f"columns[{i}] must be an object with at least a `label`.")
        if col.get("kind") != "rank" and "field" not in col:
            raise ConfigError(f"columns[{i}] ('{col.get('label')}') needs a `field` "
                              f"(only kind: rank may omit it).")
    totals = cfg.get("totals")
    if totals:
        fields = {c.get("field") for c in cfg["columns"]}
        for f in totals.get("sum", []):
            if f not in fields:
                raise ConfigError(f"totals.sum references unknown column field '{f}'.")
        if "label_field" in totals and totals["label_field"] not in fields:
            raise ConfigError(f"totals.label_field '{totals['label_field']}' is not a column.")


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def render(cfg):
    validate(cfg)

    theme = {**DEFAULT_THEME, **(cfg.get("theme") or {})}
    variables = {"today": date.today().isoformat(), **(cfg.get("vars") or {})}
    report = cfg.get("report", {}) or {}
    columns = cfg["columns"]
    rows = cfg["rows"] or []
    n = len(columns)
    t = theme  # shorthand for the CSS block below

    eyebrow = plain(report.get("eyebrow", ""), variables)
    title = plain(report.get("title", "Report"), variables)
    subtitle = plain(report.get("subtitle", ""), variables)
    recipient = plain(report.get("recipient", ""), variables)
    intro = rich(report.get("intro", ""), variables)
    preheader = report.get("subtitle") or report.get("title") or "Report"
    preheader = escape(substitute(str(preheader), variables))

    # --- dynamic CSS block (theme values resolved once here) ---
    css = (
        f"body{{margin:0;padding:0;width:100%!important;background-color:{t['ground']};"
        f"-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%}}"
        f".preheader{{display:none;max-height:0;overflow:hidden;mso-hide:all;font-size:1px;line-height:1px}}"
        f".bcell{{padding:13px 14px;vertical-align:middle;background-color:{t['paper']};"
        f"border-bottom:1px solid {t['hairline']}}}"
        f".bfirst{{padding-left:0}}"
        f".blast{{padding-right:0}}"
        f".lcell{{background-color:{t['leader_bg']}}}"
        f".no-bdr{{border-bottom:none}}"
        f".tot-top{{border-top:2px solid {t['ink']};border-bottom:none}}"
        f".r{{text-align:right}}"
        f".c{{text-align:center}}"
        f".hcell{{padding:0 14px 11px 14px;font-family:{t['mono']};font-size:10px;font-weight:bold;"
        f"letter-spacing:1.2px;text-transform:uppercase;color:{t['muted']};"
        f"border-bottom:2px solid {t['ink']};mso-line-height-rule:exactly;line-height:13px}}"
        f".rank{{font-family:{t['mono']};font-size:13px;letter-spacing:0.5px;color:{t['muted']}}}"
        f".top{{color:{t['signal']};font-weight:bold}}"
        f".txt{{font-family:{t['sans']};font-size:13px;font-weight:500;letter-spacing:0.1px;color:{t['text']}}}"
        f".num{{font-family:{t['mono']};font-size:12px;color:{t['text']}}}"
        f".dim{{color:{t['muted']}}}"
        f".met{{font-family:{t['mono']};font-size:15px;font-weight:bold;color:{t['text']}}}"
        f".pill{{font-family:{t['mono']};font-size:10px;letter-spacing:1px;text-transform:uppercase;"
        f"padding:3px 8px;border:1px solid;line-height:12px;mso-line-height-rule:exactly;white-space:nowrap}}"
        f".tot-lbl{{font-family:{t['mono']};font-size:10px;font-weight:bold;letter-spacing:1.2px;"
        f"text-transform:uppercase;color:{t['muted']}}}"
        f".tot-val{{font-family:{t['mono']};font-size:13px;font-weight:bold;color:{t['text']}}}"
        f".fn{{font-family:{t['mono']};font-size:10px;line-height:16px;"
        f"mso-line-height-rule:exactly;color:{t['muted']}}}"
        f".s-ttl{{font-family:{t['mono']};font-size:11px;font-weight:bold;letter-spacing:2.4px;"
        f"text-transform:uppercase;color:{t['signal']}}}"
        f".s-txt{{font-family:{t['sans']};font-size:14px;line-height:22px;"
        f"mso-line-height-rule:exactly;color:{t['text']}}}"
        f".s-val{{font-family:{t['mono']};font-size:19px;font-weight:bold;"
        f"color:{t['text']};line-height:22px}}"
        f".s-lbl{{font-family:{t['mono']};font-size:9px;letter-spacing:0.8px;"
        f"text-transform:uppercase;color:{t['muted']};padding-top:5px;line-height:12px}}"
        f".s-cell{{padding:0 16px}}"
        f".s-first{{padding-left:0}}"
        f".s-last{{padding-right:0}}"
        f".s-div{{border-right:1px solid {t['hairline']}}}"
        f".ftr{{font-family:{t['mono']};font-size:10px;letter-spacing:0.6px;"
        f"line-height:15px;mso-line-height-rule:exactly;color:{t['muted']}}}"
    )

    # --- dark-mode armour ---------------------------------------------------
    # Dark-mode clients recolour emails on their own. Two counters:
    #  1. color-scheme meta/CSS: tells Apple Mail & friends the email handles
    #     its own colours - do not auto-invert.
    #  2. [data-ogsc]/[data-ogsb] overrides: Outlook web/OWA stamps these
    #     attributes on elements it recoloured; matching them with !important
    #     re-asserts the design's own colours. Every coloured element carries
    #     a class so it can be pinned. (Outlook desktop's Word renderer and
    #     the Gmail app ignore these hooks - they may still tweak colours.)
    oh = theme.get("on_header", theme["signal"])
    scale = theme.get("signal_scale", SIGNAL_SCALE)
    badge_colors = list(dict.fromkeys(
        list(DEFAULT_BADGES.values())
        + [c for col in columns if col.get("kind") == "badge"
           for c in (col.get("palette") or {}).values()]
        + FALLBACK_BADGES))
    badge_cls = {c: f"bd{i}" for i, c in enumerate(badge_colors)}

    def _dm(sel, decl):
        return (f"[data-ogsc] {sel},{sel}[data-ogsc],"
                f"[data-ogsb] {sel},{sel}[data-ogsb]{{{decl}}}")

    dm = ":root{color-scheme:light;supported-color-schemes:light}"
    for sel, decl in [
        (".ground",  f"background-color:{t['ground']} !important"),
        (".card",    f"background-color:{t['paper']} !important"),
        (".band",    f"background-color:{t['ink']} !important"),
        (".rail",    f"background-color:{t['signal']} !important"),
        (".rule",    f"background-color:{oh} !important"),
        (".eyeb",    f"color:{oh} !important"),
        (".ttl",     "color:#ffffff !important"),
        (".sub",     f"color:{t['subtle']} !important"),
        (".bodybg",  f"background-color:{t['paper']} !important"),
        (".intro",   f"color:{t['text']} !important"),
        (".bcell",   f"background-color:{t['paper']} !important"),
        (".lcell",   f"background-color:{t['leader_bg']} !important"),
        (".hcell",   f"color:{t['muted']} !important"),
        (".rank",    f"color:{t['muted']} !important"),
        (".top",     f"color:{t['signal']} !important"),
        (".txt",     f"color:{t['text']} !important"),
        (".num",     f"color:{t['text']} !important"),
        (".dim",     f"color:{t['muted']} !important"),
        (".met",     f"color:{t['text']} !important"),
        (".tot-lbl", f"color:{t['muted']} !important"),
        (".tot-val", f"color:{t['text']} !important"),
        (".fn",      f"color:{t['muted']} !important"),
        (".s-ttl",   f"color:{t['signal']} !important"),
        (".s-txt",   f"color:{t['text']} !important"),
        (".s-val",   f"color:{t['text']} !important"),
        (".s-lbl",   f"color:{t['muted']} !important"),
        (".ftr",     f"color:{t['muted']} !important"),
        (".ftrbg",   f"background-color:{t['paper']} !important"),
        (".panelbg", f"background-color:{t['panel']} !important"),
        (".srule",   f"background-color:{t['signal']} !important"),
        (".fsq",     f"background-color:{t['signal']} !important"),
        (".slt",     f"background-color:{t['track']} !important"),
    ]:
        dm += _dm(sel, decl)
    for i, c in enumerate(scale):
        dm += _dm(f".sl{i}", f"background-color:{c} !important")
    for c, cls in badge_cls.items():
        dm += _dm(f".{cls}", f"color:{c} !important;border-color:{c} !important;"
                             f"background-color:transparent !important")
    css += dm

    # Resolve badge colours (config palette merged over defaults, with fallback).
    badge_state = {"palette": dict(DEFAULT_BADGES), "next": 0}

    def badge_color(col, value):
        merged = {**badge_state["palette"], **(col.get("palette") or {})}
        key = str(value)
        if key in merged:
            return merged[key]
        color = FALLBACK_BADGES[badge_state["next"] % len(FALLBACK_BADGES)]
        badge_state["next"] += 1
        badge_state["palette"][key] = color
        return color

    # --- header row of the table ---
    header_cells = []
    for i, col in enumerate(columns):
        first, last = i == 0, i == n - 1
        align = col.get("align") or default_align(col)
        width_attr = f' width="{col["width"]}"' if col.get("width") else ""
        header_cells.append(
            f'<td{width_attr} class="{header_cell_classes(align, first, last)}">'
            f'{plain(col["label"], variables)}</td>'
        )
    header_row = "<tr>" + "".join(header_cells) + "</tr>"

    # --- body rows ---
    body = []
    total = len(rows)
    has_totals = bool(cfg.get("totals"))
    for r_idx, row in enumerate(rows):
        leader = r_idx == 0
        last_row = (r_idx == total - 1) and not has_totals
        cells = []
        for c_idx, col in enumerate(columns):
            first, last = c_idx == 0, c_idx == n - 1
            align = col.get("align") or default_align(col)
            kind = col.get("kind", "text")
            raw = cell_value(row, col, c_idx)
            if kind == "rank":
                content = rank_content(r_idx + 1)
            elif kind == "signal":
                content = signal_content(theme, raw, col.get("thresholds", DEFAULT_THRESHOLDS))
            elif kind == "badge":
                b_color = badge_color(col, raw)
                content = badge_content(raw, b_color, align, badge_cls.get(b_color, ""))
            elif kind == "metric":
                content = metric_content(escape(fmt_value(raw, col.get("format"))))
            elif kind == "num":
                content = num_content(escape(fmt_value(raw, col.get("format"))), col.get("muted"))
            else:
                content = text_content(escape(fmt_value(raw, col.get("format"))))
            cells.append(
                f'<td class="{body_cell_classes(align, first, last, leader, last_row)}">{content}</td>'
            )
        body.append("<tr>" + "".join(cells) + "</tr>")

    # --- optional totals row ---
    if has_totals:
        totals = cfg["totals"]
        sums = {}
        for idx, col in enumerate(columns):
            if col.get("field") in totals.get("sum", []):
                s = 0.0
                for row in rows:
                    try:
                        s += float(cell_value(row, col, idx))
                    except (TypeError, ValueError):
                        pass
                sums[col["field"]] = int(s) if s == int(s) else s
        cells = []
        for c_idx, col in enumerate(columns):
            first, last = c_idx == 0, c_idx == n - 1
            align = col.get("align") or default_align(col)
            if col.get("field") in sums:
                content = f'<span class="tot-val">{escape(fmt_value(sums[col["field"]], col.get("format")))}</span>'
            elif col.get("field") == totals.get("label_field"):
                content = f'<span class="tot-lbl">{plain(totals.get("label", "TOTAL"), variables)}</span>'
            else:
                content = ""
            cells.append(
                f'<td class="{body_cell_classes(align, first, last, False, False, bold_top=True)}">{content}</td>'
            )
        body.append("<tr>" + "".join(cells) + "</tr>")

    body_html = "".join(body)

    # --- footnotes ---
    footnote_rows = ""
    for i, note in enumerate(report.get("footnotes", []) or []):
        pad = "22px" if i == 0 else "5px"
        footnote_rows += (
            f'<tr><td class="fn" style="padding-top:{pad};">{rich(note, variables)}</td></tr>'
        )

    # --- footer ---
    footer_lines = report.get("footer", []) or []
    footer_rows = ""
    for i, line in enumerate(footer_lines):
        pad = "0" if i == 0 else "4px"
        footer_rows += (
            f'<tr><td class="ftr" style="padding-top:{pad};">{plain(line, variables)}</td></tr>'
        )

    on_header = theme.get("on_header", theme["signal"])  # accent ON the header band
    eyebrow_block = (
        f'<tr><td class="eyeb" style="padding-bottom:10px; font-family:{theme["mono"]}; font-size:11px; '
        f'font-weight:bold; letter-spacing:2.4px; text-transform:uppercase; color:{on_header};">'
        f'{eyebrow}</td></tr>' if eyebrow else ""
    )
    subtitle_block = (
        f'<tr><td class="sub" style="padding-top:14px; font-family:{theme["mono"]}; font-size:11px; '
        f'letter-spacing:0.4px; line-height:17px; mso-line-height-rule:exactly; color:{theme["subtle"]};">'
        f'{subtitle}</td></tr>' if subtitle else ""
    )
    greeting = f"Dear {recipient}," if recipient else ""
    greeting_block = (
        f'<tr><td class="intro" style="font-family:{theme["sans"]}; font-size:14px; line-height:22px; '
        f'mso-line-height-rule:exactly; color:{theme["text"]}; padding-bottom:12px;">{greeting}</td></tr>'
        if greeting else ""
    )
    # 36px rule under the title (on_header colour so it shows on a coloured band)
    rule_block = (
        '<tr><td style="padding-top:18px;">'
        f'<table role="presentation" border="0" cellpadding="0" cellspacing="0"><tr>'
        f'<td width="36" height="2" bgcolor="{on_header}" class="rule" '
        f'style="width:36px; height:2px; background-color:{on_header}; font-size:0; line-height:0;">&nbsp;</td>'
        '</tr></table></td></tr>'
    )

    # --- optional summary band at the bottom ---
    summary = cfg.get("summary")
    summary_band = ""
    if summary:
        s_title = plain(summary.get("title", "Summary"), variables)
        inner = [
            f'<tr><td class="s-ttl">{s_title}</td></tr>',
            '<tr><td style="padding-top:12px;">'
            f'<table role="presentation" border="0" cellpadding="0" cellspacing="0"><tr>'
            f'<td width="28" height="2" bgcolor="{theme["signal"]}" class="srule" style="width:28px; height:2px; '
            f'background-color:{theme["signal"]}; font-size:0; line-height:0;">&nbsp;</td>'
            '</tr></table></td></tr>',
        ]
        if summary.get("text"):
            inner.append(
                f'<tr><td class="s-txt" style="padding-top:16px;">{rich(summary["text"], variables)}</td></tr>'
            )
        stats = summary.get("stats", []) or []
        if stats:
            ns = len(stats)
            w = max(1, round(100 / ns))
            scells = []
            for i, st in enumerate(stats):
                first_s, last_s = i == 0, i == ns - 1
                cls = _cls("s-cell",
                           "s-first" if first_s else "",
                           "s-last" if last_s else "s-div")
                scells.append(
                    f'<td width="{w}%" valign="top" class="{cls}">'
                    f'<div class="s-val">{plain(st.get("value", ""), variables)}</div>'
                    f'<div class="s-lbl">{plain(st.get("label", ""), variables)}</div></td>'
                )
            inner.append(
                '<tr><td style="padding-top:20px;">'
                '<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" '
                'style="width:100%;"><tr>' + "".join(scells) + '</tr></table></td></tr>'
            )
        summary_band = (
            f'<tr><td class="panelbg" style="background-color:{theme["panel"]}; border-top:1px solid {theme["hairline"]}; '
            f'padding:28px 40px 30px 40px;">'
            f'<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%">'
            + "".join(inner) + '</table></td></tr>'
        )

    html = f"""<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta http-equiv="X-UA-Compatible" content="IE=edge">
  <meta name="x-apple-disable-message-reformatting">
  <meta name="color-scheme" content="light">
  <meta name="supported-color-schemes" content="light">
  <title>{title}</title>
  <!--[if mso]>
  <noscript><xml><o:OfficeDocumentSettings>
    <o:PixelsPerInch>96</o:PixelsPerInch><o:AllowPNG/>
  </o:OfficeDocumentSettings></xml></noscript>
  <![endif]-->
  <style>{css}</style>
</head>
<body>

  <div class="preheader" style="color:{theme['ground']};">{preheader}</div>

  <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" class="ground" style="background-color:{theme['ground']};">
    <tr>
      <td align="center" style="padding:28px 14px;">

        <!--[if mso]>
        <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="870" align="center"><tr><td>
        <![endif]-->

        <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="870" class="card" style="width:870px; max-width:870px; background-color:{theme['paper']}; border:1px solid {theme['hairline']};">

          <!-- top accent rail -->
          <tr><td height="3" bgcolor="{theme['signal']}" class="rail" style="height:3px; background-color:{theme['signal']}; font-size:0; line-height:0;">&nbsp;</td></tr>

          <!-- header band -->
          <tr>
            <td bgcolor="{theme['ink']}" class="band" style="background-color:{theme['ink']}; background-image:linear-gradient(160deg, {theme['ink']} 0%, {theme['ink2']} 100%); padding:38px 40px 32px 40px;">
              <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%">
                {eyebrow_block}
                <tr>
                  <td class="ttl" style="font-family:{theme['sans']}; font-size:27px; line-height:32px; mso-line-height-rule:exactly; font-weight:bold; letter-spacing:-0.4px; color:#ffffff;">
                    {title}
                  </td>
                </tr>
                {rule_block}
                {subtitle_block}
              </table>
            </td>
          </tr>

          <!-- body -->
          <tr>
            <td class="bodybg" style="background-color:{theme['paper']}; padding:34px 40px 14px 40px;">

              <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%">
                {greeting_block}
                <tr>
                  <td class="intro" style="font-family:{theme['sans']}; font-size:14px; line-height:22px; mso-line-height-rule:exactly; color:{theme['text']}; padding-bottom:24px;">
                    {intro}
                  </td>
                </tr>
              </table>

              <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="width:100%; border-collapse:collapse;">
                {header_row}
                {body_html}
              </table>

              <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%">
                {footnote_rows}
              </table>

            </td>
          </tr>

          {summary_band}

          <!-- footer -->
          <tr>
            <td class="ftrbg" style="background-color:{theme['paper']}; border-top:1px solid {theme['hairline']}; padding:20px 40px 24px 40px;">
              <table role="presentation" border="0" cellpadding="0" cellspacing="0">
                <tr>
                  <td valign="middle" style="padding-right:10px;">
                    <table role="presentation" border="0" cellpadding="0" cellspacing="0"><tr>
                      <td width="8" height="8" bgcolor="{theme['signal']}" class="fsq" style="width:8px; height:8px; background-color:{theme['signal']}; font-size:0; line-height:0;">&nbsp;</td>
                    </tr></table>
                  </td>
                  <td valign="middle">
                    <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%">
                      {footer_rows}
                    </table>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

        </table>

        <!--[if mso]>
        </td></tr></table>
        <![endif]-->

      </td>
    </tr>
  </table>

</body>
</html>"""
    unresolved = sorted(set(re.findall(r"\{(\w+)\}", html)))
    if unresolved:
        raise ConfigError(
            f"unresolved placeholder(s) {unresolved} - add matching keys to `vars`, "
            "or remove the braces and inline the computed value."
        )

    # The sending tool converts every literal newline in this string to a
    # <br>. Strip newlines and the indentation whitespace they leave behind
    # between tags so none survive into the injected content.
    html = html.replace("\n", "")
    html = re.sub(r">\s+<", "><", html)
    return html


# ---------------------------------------------------------------------------
# CLI — prints HTML to stdout; NEVER writes a file. Errors go to stderr.
# ---------------------------------------------------------------------------
def main(argv):
    if len(argv) < 2:
        sys.stderr.write("Usage: python -m email_template_builder.freeform_engine <config.yaml|config.json>\n")
        return 1
    try:
        html = render(load_config(argv[1]))
    except ConfigError as e:
        sys.stderr.write(f"CONFIG ERROR: {e}\n")
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(html)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
