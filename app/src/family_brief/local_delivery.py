"""Where the Brief goes in local-only mode (local_only.py): a folder on this computer instead of an
email. Each evening's is kept by its date, and `latest.html` is the newest."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Config

log = logging.getLogger(__name__)

FOLDER = "briefs"


def folder(cfg: Config) -> Path:
    return cfg.archive.resolved_dir() / FOLDER


def save(cfg: Config, subject: str, text: str, html: str | None, to: list[str],
         attachments: list[tuple[str, bytes, str]] | None = None) -> Path:
    """Saves one mail to the folder and gives its page. Named by its day and its readers, so one
    evening's versions in two languages don't replace each other; a later run the same day does."""
    out = folder(cfg)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    readers = re.sub(r"[^\w-]+", "-", "-".join(a.partition("@")[0] for a in to)).strip("-") or "brief"
    kind = re.sub(r"[^\w-]+", "-", subject.partition("·")[0]).strip("-")  # the Brief or Weekend Picks
    stem = f"{datetime.now():%Y-%m-%d}-{kind[:40]}-{readers[:60]}"
    page = out / f"{stem}.html"
    _write(page, (html or f"<!doctype html><meta charset=utf-8><pre>{_escaped(text)}</pre>").encode())
    _write(out / "latest.html", page.read_bytes())
    for name, payload, _ in attachments or []:
        _write(out / f"{stem}-{Path(name).name}", payload)
    log.info("Brief saved to %s", page)
    return page


def _write(path: Path, content: bytes) -> None:
    partial = path.with_name(f".{path.name}.partial")
    partial.write_bytes(content)
    partial.chmod(0o600)
    partial.replace(path)


def _escaped(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;")
