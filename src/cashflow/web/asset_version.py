"""Versioned URLs for the dashboard build's fixed-name assets.

The dashboard build ships a few files under fixed names (fonts.css, app.js,
the background video and its poster). They change on every deploy, so serving
them with a one-year immutable header lets a returning client keep the old
build until the cache expires. This module hashes the build bytes and serves
them under a version prefix:

    /static/qafloor-dashboard/v<hash>/app.js

There the immutable header is correct because the URL changes with the bytes.
The unversioned paths still work, but they are served no-store, so a deploy
reaches every client immediately and no stable URL is pinned for a year.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable

DASHBOARD_DIR = Path(__file__).resolve().parent / "static" / "qafloor-dashboard"
PREFIX = "/static/qafloor-dashboard"
VERSION_LENGTH = 12
IMMUTABLE = "public, max-age=31536000, immutable"
NO_STORE = "no-store"

# Files that are not content-hashed by the build and therefore need the
# version prefix. The build's own hashed chunks (assets/index-*.js) are already
# immutable by name and are not part of this scheme.
FIXED_FILES = ("app.js", "fonts.css")
FIXED_DIRS = ("fonts", "assets")

_VERSIONED = re.compile(
    r"^" + re.escape(PREFIX) + r"/v[0-9a-f]{%d}/" % VERSION_LENGTH
)
_ALREADY_VERSIONED = re.compile(
    re.escape(PREFIX) + r"/v[0-9a-f]{%d}/" % VERSION_LENGTH
)

_cache: tuple[tuple, str] | None = None


def _build_files() -> list[Path]:
    files = [DASHBOARD_DIR / name for name in FIXED_FILES
             if (DASHBOARD_DIR / name).is_file()]
    for name in FIXED_DIRS:
        folder = DASHBOARD_DIR / name
        if folder.is_dir():
            files.extend(path for path in sorted(folder.rglob("*")) if path.is_file())
    return files


def _signature(files: Iterable[Path]) -> tuple:
    return tuple(
        (str(path.relative_to(DASHBOARD_DIR)), path.stat().st_mtime_ns, path.stat().st_size)
        for path in files
    )


def build_id() -> str:
    """A short hash of the dashboard build bytes, stable until a file changes."""
    global _cache
    files = _build_files()
    signature = _signature(files)
    if _cache is None or _cache[0] != signature:
        digest = hashlib.sha256()
        for path in sorted(files, key=lambda item: str(item.relative_to(DASHBOARD_DIR))):
            relative = str(path.relative_to(DASHBOARD_DIR))
            digest.update(relative.encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
        _cache = (signature, digest.hexdigest()[:VERSION_LENGTH])
    return _cache[1]


def version_in_path(path: str) -> str | None:
    """The build version in a /static/qafloor-dashboard/v<hash>/... path."""
    match = re.match(
        r"^" + re.escape(PREFIX) + r"/v([0-9a-f]{%d})/" % VERSION_LENGTH, path
    )
    return match.group(1) if match else None


def is_versioned(path: str) -> bool:
    return version_in_path(path) is not None


def inject(html: str) -> str:
    """Point every unversioned dashboard asset URL at the current build."""
    if _ALREADY_VERSIONED.search(html):
        return html
    return html.replace(PREFIX + "/", f"{PREFIX}/v{build_id()}/")


def unversioned(path: str) -> str:
    """The unversioned /static/qafloor-dashboard/... path for a URL."""
    return _VERSIONED.sub(PREFIX + "/", path)