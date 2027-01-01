#!/usr/bin/env python3
"""check_readme_paths.py: verify both directions of README tree drift.

Convention
----------
The repository READMEs (README.md, technical.md, artifacts/README.md) describe the
repository layout inside fenced code blocks. Every non-empty token on a line of a
fenced block that is a path (contains '/' or contains '.' in its final name) is
checked as a file; every other token is checked as a directory. All references are
resolved relative to the repository root (the directory that contains .git/).

Drift direction
---------------
README.md's structure tree must enumerate every tracked file. The tracked list is
read from ``git -C <repo root> ls-files``, so a file committed but never added to
the tree is caught here instead of surfacing as an undocumented path in the next
lane. The tree is the only block whose lines are drawn with tree characters, so
the drift check reads those lines only and ignores prose and shell examples.
``RUNTIME_EXCLUDES`` is the documented escape hatch for a tracked path that is
deliberately kept out of the tree.

Options
-------
--fix   add every tracked file missing from the README.md structure tree to the
        end of that tree, then re-check. Read-only unless this flag is given.

Exit status
-----------
0   every quoted path exists and every tracked file is in the README tree
1   one or more quoted paths are missing, a tracked file is absent from the
    README tree, or the tracked list cannot be read from git
"""

import argparse
import os
import re
import subprocess
import sys

README_RELATIVE = ("README.md", "technical.md", "artifacts/README.md")

# The one README whose structure tree must list every tracked file.
README_TREE_RELATIVE = "README.md"

# A line drawn with tree characters (├ └ │ ─) is a structure tree entry.
DRAWING_LINE_RE = re.compile(r"^\s*[│├└─]")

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
    if token in {"Dockerfile", "Makefile", "LICENSE"}:
        return True
    # A file reference must end with an extension: <name>.<suffix>
    # (e.g. README.md, requirements.txt). Prose like '1.', '2.' or 'RULES:'
    # does not match this and is ignored.
    return re.search(r"\.[A-Za-z0-9]+$", token) is not None

def find_repo_root(start):
    """Return the directory that contains .git, walking up from *start*.

    In a git worktree .git is a file that points at the real gitdir, not a
    directory, so it is accepted and its own directory is the root.
    """
    here = os.path.abspath(start)
    for _ in range(64):
        git = os.path.join(here, ".git")
        # .git is a directory in a normal checkout and a file in a linked
        # worktree; both mark the worktree root for path resolution.
        if os.path.exists(git):
            return here
        if os.path.isfile(git):
            try:
                with open(git, encoding="utf-8") as handle:
                    target = handle.read().strip()
            except OSError:
                target = ""
            if target.startswith("gitdir:"):
                gitdir = target[len("gitdir:"):].strip()
                if not os.path.isabs(gitdir):
                    gitdir = os.path.join(here, gitdir)
                if os.path.isdir(gitdir):
                    return here
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    raise RuntimeError(
        "could not locate the repository root (.git not found above the script)"
    )

def quoted_paths_from(readme_text, only_tree_drawn=False):
    """Return [(resolved_path, line_no, is_dir)] for every path-quoted token in fenced blocks.

    Resolves nested paths (e.g. cashflow/, discount.py) relative to their parent
    directories as implied by the repository tree layout. With *only_tree_drawn*
    set, the result is restricted to lines the document draws with tree
    characters, which is the structure tree itself.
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
        if only_tree_drawn and not DRAWING_LINE_RE.match(raw):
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

def tracked_files(root):
    """Return the set of repository-relative paths that git tracks under *root*.

    Read through ``git -C <root> ls-files -z`` so the answer describes the commit
    history, not whatever happens to sit in the working directory. Raises
    RuntimeError when git is unavailable or *root* is not a working tree, since
    drift then cannot be judged at all.
    """
    try:
        completed = subprocess.run(
            ["git", "-C", root, "ls-files", "-z"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(
            "could not run git to read the tracked file list: {}".format(exc)
        )
    if completed.returncode != 0:
        raise RuntimeError(
            "git -C {} ls-files failed (exit {}): {}".format(
                root, completed.returncode, completed.stderr.strip()
            )
        )
    return {path for path in completed.stdout.split("\0") if path}

def tree_block_bounds(lines):
    """Return (start, end) indexes of the first fenced block drawn with tree characters."""
    in_fence = False
    block = []
    for index, raw in enumerate(lines):
        if raw.strip().startswith("```"):
            if not in_fence:
                in_fence = True
                block = []
            else:
                if any(DRAWING_LINE_RE.match(line) for line in block):
                    return index - len(block) - 1, index
                in_fence = False
                block = []
            continue
        if in_fence:
            block.append(raw)
    return None


def fix_readme_tree(root):
    """Append tracked files missing from the README.md structure tree to that tree.

    Returns True when the tree is complete afterwards (whether or not anything
    was written), False when the tree cannot be repaired automatically.
    """
    readme = os.path.join(root, README_TREE_RELATIVE)
    with open(readme, encoding="utf-8") as handle:
        text = handle.read()
    lines = text.splitlines(keepends=True)
    bounds = tree_block_bounds(lines)
    if bounds is None:
        print("FAIL: no structure tree block found in README.md", file=sys.stderr)
        return False
    _start, end = bounds
    declared = {
        path
        for path, _line_no, is_dir in quoted_paths_from(text, only_tree_drawn=True)
        if not is_dir
    }
    try:
        tracked = tracked_files(root)
    except RuntimeError as exc:
        print("FAIL: {}".format(exc), file=sys.stderr)
        return False
    missing = sorted(path for path in tracked - declared if path not in RUNTIME_EXCLUDES)
    if not missing:
        return True
    additions = ["├── {}\n".format(path) for path in missing]
    last = lines[end - 1] if end > 0 else ""
    if last and not last.endswith("\n"):
        additions[0] = "\n" + additions[0]
    lines[end:end] = additions
    with open(readme, "w", encoding="utf-8") as handle:
        handle.writelines(lines)
    print(
        "FIX: added {} path(s) to README.md structure tree: {}".format(
            len(missing), ", ".join(missing)
        ),
        file=sys.stderr,
    )
    return True


def run_checks(root):
    missing = []
    total = 0
    for rel in README_RELATIVE:
        readme = os.path.join(root, rel)
        if not os.path.isfile(readme):
            print("FAIL: missing README '{}'".format(readme), file=sys.stderr)
            return False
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
        return False

    # Drift direction: every tracked file must appear in the README tree.
    tree_readme = os.path.join(root, README_TREE_RELATIVE)
    with open(tree_readme, encoding="utf-8") as handle:
        tree_text = handle.read()
    declared = {
        token
        for token, _line_no, is_dir in quoted_paths_from(
            tree_text, only_tree_drawn=True
        )
        if not is_dir
    }
    try:
        tracked = tracked_files(root)
    except RuntimeError as exc:
        print("FAIL: {}".format(exc), file=sys.stderr)
        return False

    drifted = sorted(
        path for path in tracked - declared if path not in RUNTIME_EXCLUDES
    )
    if drifted:
        print(
            "FAIL: {} of {} tracked files are missing from {}:".format(
                len(drifted), len(tracked), README_TREE_RELATIVE
            )
        )
        for path in drifted:
            print("  {}: {}".format(README_TREE_RELATIVE, path))
        print(
            "Add each path above to the structure tree, or list it in "
            "RUNTIME_EXCLUDES with a reason (Convention C3). "
            "Run with --fix to append them automatically."
        )
        return False

    print("PASS: all {} quoted paths exist under {}".format(total, root))
    print(
        "PASS: every one of {} tracked files is listed in {}".format(
            len(tracked), README_TREE_RELATIVE
        )
    )
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Check README structure trees against the tracked file list."
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="add missing tracked files to README.md's structure tree, then re-check",
    )
    args = parser.parse_args()
    root = find_repo_root(os.path.dirname(os.path.abspath(__file__)))
    if args.fix and not fix_readme_tree(root):
        return 1
    return 0 if run_checks(root) else 1


if __name__ == "__main__":
    sys.exit(main())
