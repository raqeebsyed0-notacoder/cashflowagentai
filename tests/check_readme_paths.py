#!/usr/bin/env python3
"""check_readme_paths.py — verify that every file path quoted in the repo READMEs exists.

Convention
----------
The repository READMEs (README.md, technical.md, artifacts/README.md) describe the
repository layout inside fenced code blocks. Every non-empty token on a line of a
fenced block that is a path (contains '/' or contains '.' in its final name) is
checked as a file; every other token is checked as a directory. All references are
resolved relative to the repository root (the directory that contains .git/).

Exit status
-----------
0   every quoted path exists
1   one or more quoted paths are missing
"""

import os
import re
import sys

README_RELATIVE = ("README.md", "technical.md", "artifacts/README.md")

FENCE_RE = re.compile(r"^```")
TREE_CHARS_RE = re.compile(r"^[\s│├└─]+")


def looks_like_path(token):
    """True when the token names a file or directory (not diagram/prose text).

    A token is a path when it is a directory entry (ends with '/') or a file
    name/directory path: it contains '/' or its final name carries an
    extension ('.extension').
    """
    if not token or token in (".", ".."):
        return False
    if token.endswith("/"):
        return True
    if "/" in token:
        return True
    # A file reference must end with an extension: <name>.<suffix>
    # (e.g. README.md, requirements.txt). Prose like '1.', '2.' or 'RULES:'
    # does not match this and is ignored.
    return re.search(r"\.[A-Za-z0-9]+$", token) is not None


def find_repo_root(start):
    """Return the directory that contains .git, walking up from *start*."""
    here = os.path.abspath(start)
    for _ in range(64):
        if os.path.isdir(os.path.join(here, ".git")):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    raise RuntimeError(
        "could not locate the repository root (.git not found above the script)"
    )


def quoted_paths_from(readme_text):
    """Return [(resolved_path, line_no, is_dir)] for every path-quoted token in fenced blocks.

    Resolves nested paths (e.g. cashflow/, discount.py) relative to their parent
    directories as implied by the repository tree layout.
    """
    quoted = []
    in_fence = False
    # Stack of directory names (relative to repo root) currently open in the tree.
    dir_stack = []
    for line_no, raw in enumerate(readme_text.splitlines(), start=1):
        stripped = raw.strip()
        if FENCE_RE.match(stripped):
            in_fence = not in_fence
            continue
        if not in_fence:
            continue
        if not stripped:
            continue
        # Strip tree decorations (├──, │, └──, ─) and take the first word.
        after_strip = TREE_CHARS_RE.sub("", raw).strip()
        if not after_strip:
            continue
        token = after_strip.split()[0]
        if not token or token in (".", ".."):
            continue
        if not looks_like_path(token):
            continue
        # Determine the tree depth from the prefix length (chars before the token):
        #   prefix ~3 chars  -> depth 0  (root children, e.g. "├── src/")
        #   prefix ~8 chars  -> depth 1  (children of a depth-1 dir)
        #   prefix ~11 chars -> depth 2  (children of a depth-2 dir)
        prefix_len = len(raw) - len(after_strip)
        if prefix_len <= 4:
            depth = 0
        elif prefix_len <= 9:
            depth = 1
        else:
            depth = 2
        # Trim the directory stack to the current depth.
        del dir_stack[depth:]
        is_dir = token.endswith("/")
        # C3 — Convention C3 (Tree upkeep): any lane that adds or deletes a
        # tracked file must update README.md's structure tree in the same lane.
        # Without this, the checker turns red for all downstream lanes.
        if is_dir:
            dir_stack.append(token.rstrip("/"))
            resolved = "/".join(dir_stack)
        else:
            resolved = "/".join(dir_stack + [token])
        quoted.append((resolved, line_no, is_dir))
    return quoted


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    root = find_repo_root(script_dir)

    missing = []
    total = 0
    for rel in README_RELATIVE:
        readme = os.path.join(root, rel)
        if not os.path.isfile(readme):
            print("FAIL: missing README '{}'".format(readme), file=sys.stderr)
            return 1
        with open(readme, encoding="utf-8") as handle:
            text = handle.read()
        for token, line_no, is_dir in quoted_paths_from(text):
            total += 1
            candidate = os.path.normpath(os.path.join(root, token))
            if is_dir:
                exists = os.path.isdir(candidate)
            else:
                exists = os.path.isfile(candidate)
            if not exists:
                missing.append((rel, line_no, token))

    if missing:
        print("FAIL: {}/{} quoted paths do not exist:".format(len(missing), total))
        for rel, line_no, token in missing:
            print("  {}:{}: {}".format(rel, line_no, token))
        return 1

    print("PASS: all {} quoted paths exist under {}".format(total, root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
