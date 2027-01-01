"""Read one file from a tenant's upload root without leaving it.

The rule, applied before any read:

  * the caller's path must be relative and must not contain a parent
    component ("..") after normalization;
  * an absolute path is refused;
  * the resolved path must stay inside the upload root, including after
    symlinks are resolved, so a link inside the root cannot point outside;
  * the target must be a regular file and within the read size limit.

The bridge refuses the same way before it sends a request, so a traversal
never reaches Qafloor. The server must apply the same rule to the path it
receives; the bridge is not a substitute for that check on the server side.
"""

from __future__ import annotations

import os
from pathlib import Path

MAX_READ_BYTES = 20 * 1024 * 1024


class UploadPathRefused(ValueError):
    """The requested path is not a regular file inside the tenant upload root."""


def _components(raw: str) -> list[str]:
    """Split on both separators and drop empty and "." parts."""
    return [part for part in raw.replace("\\", "/").split("/") if part not in ("", ".")]


def resolve_upload(root: str | Path, user_path: str) -> Path:
    """Return the file ``user_path`` names inside ``root``, or refuse.

    Raises UploadPathRefused for an empty path, an absolute path, a parent
    component, a path that resolves outside the root (including through a
    symlink), a missing file and a non-regular file.
    """
    if not isinstance(user_path, str) or not user_path.strip():
        raise UploadPathRefused("the file path is empty")
    if "\x00" in user_path:
        raise UploadPathRefused("the file path contains a NUL byte")
    if user_path.startswith("/"):
        raise UploadPathRefused("absolute paths are refused")
    parts = _components(user_path)
    if not parts:
        raise UploadPathRefused("the file path is empty")
    if ".." in parts:
        raise UploadPathRefused("parent traversal is refused")

    root_path = Path(root).resolve()
    candidate = (root_path / Path(*parts)).resolve()
    if candidate != root_path and root_path not in candidate.parents:
        raise UploadPathRefused("the path escapes the tenant upload root")
    if not candidate.is_file():
        raise UploadPathRefused("not a file inside the tenant upload root")
    return candidate


def read_upload(
    root: str | Path,
    user_path: str,
    max_bytes: int = MAX_READ_BYTES,
) -> str:
    """Read one uploaded file as text, confined to the tenant upload root."""
    target = resolve_upload(root, user_path)
    size = target.stat().st_size
    if size > max_bytes:
        raise UploadPathRefused(
            f"the file is {size} bytes, over the {max_bytes} byte read limit"
        )
    # os.path.realpath is already applied by resolve_upload; normpath keeps the
    # name canonical before it is handed to the server.
    return target.read_text(encoding="utf-8", errors="replace")