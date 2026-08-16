"""
email_template_builder — a config-driven engine that turns a YAML/JSON
report definition into a bulletproof, Outlook-safe HTML email string.

Two interchangeable engines are included, sharing one config schema:

    fixed_engine     render(cfg) -> html      # header packed into one flowing cell
    freeform_engine  render(cfg) -> html      # header rows stack independently

Both expose the same public API (`render`, `load_config`, `ConfigError`).
Pick whichever module suits your layout needs; see README.md for the full
schema and the difference between the two.

Quick start:

    from email_template_builder.fixed_engine import render, load_config
    html = render(load_config("config.yaml"))

    # or, with a config you already have as a dict:
    from email_template_builder.freeform_engine import render
    html = render({"columns": [...], "rows": [...]})
"""

from . import fixed_engine, freeform_engine

__version__ = "0.1.0"

__all__ = ["fixed_engine", "freeform_engine", "__version__"]
