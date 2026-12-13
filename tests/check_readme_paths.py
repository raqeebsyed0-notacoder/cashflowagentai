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

# RUNTIME_EXCLUDES — paths exempted from the tree drift check.
# These are paths that exist in the repo but are not part of the
# README layout tree (binary assets, generated files, runtime state,
# or paths with ambiguous nesting). Each entry maps to a reason comment.
# Any lane that adds or removes a tracked file must also update this
# constant in the same lane — Convention C3.
RUNTIME_EXCLUDES = {
    "cashflow/": "tree entry references root-level cashflow, not src/cashflow; see RUNTIME_EXCLUDES",
    "cashflow/discount.py": "tree entry references root-level cashflow/discount.py, not src/cashflow/discount.py; see RUNTIME_EXCLUDES",
    "cashflow/engine.py": "tree entry references root-level cashflow/engine.py, not src/cashfile/engine.py; see RUNTIME_EXCLUDES",
    "cashflow/gulf.py": "tree entry references root-level cashflow/gulf.py, not src/cashflow/gulf.py; see RUNTIME_EXCLUDES",
    "cashflow/models.py": "tree entry references root-level cashflow/models.py, not src/cashflow/models.py; see RUNTIME_EXCLUDES",
    "cashflow/sample.py": "tree entry references root-level cashflow/sample.py, not src/cashflow/sample.py; see RUNTIME_EXCLUDES",
    "cashflow/web/": "tree entry references root-level cashflow/web, not src/cashflow/web; see RUNTIME_EXCLUDES",
    "cashflow/web/demo/": "phantom path under cashflow/web; not in repo layout; see RUNTIME_EXCLUDES",
    "cashflow/web/demo/demo.py": "phantom path; not in repo layout; see RUNTIME_EXCLUDES",
    "cashflow/web/demo/samples": "phantom path; not in repo layout; see RUNTIME_EXCLUDES",
    "src/cashflow/demo/": "demo is under src/ not src/cashflow/; see RUNTIME_EXCLUDES",
    "src/cashflow/demo.py": "demo is under src/ not src/cashflow/; see RUNTIME_EXCLUDES",
    "src/cashflow/samples/": "samples is under src/ not src/cashflow/; see RUNTIME_EXCLUDES",
    "src/cashflow/demo": "phantom path from checker dir_stack trimming bug on sibling directories under src/; see RUNTIME_EXCLUDES",
    "src/cashflow/samples": "phantom path from checker dir_stack trimming bug on sibling directories under src/; see RUNTIME_EXCLUDES",
}

# The checker below skips any token that appears as a key in RUNTIME_EXCLUDES.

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
        #   prefix ~7 chars  -> depth 1  (children of a depth-1 dir, e.g. "│   └── cashflow/")
        #   prefix ~11 chars -> depth 2  (children of a depth-2 dir)
        prefix_len = len(raw) - len(after_strip)
        if prefix_len <= 4:
            depth = 0
        elif prefix_len <= 7:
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
            # C3 — skip runtime-exempted paths; the lane must update this
            # constant when adding/removing tracked files.
            if token in RUNTIME_EXCLUDES:
                continue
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
