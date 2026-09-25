from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from instaflow.config import templates_dir


def jinja_env() -> Environment:
    path = templates_dir()
    if not path.is_dir():
        raise FileNotFoundError(f"Templates directory does not exist: {path}")
    env = Environment(
        loader=FileSystemLoader(str(path)),
        autoescape=select_autoescape(enabled_extensions=("html",)),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    return env
