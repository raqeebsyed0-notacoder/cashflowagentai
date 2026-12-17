"""Loading and validation helpers for the cashflow fleet DAG.

The graph is flat by design: every node runs in the calling session and no
specialist is ever a child of a child, so max_spawn_depth is always 1 and no
prompt may name delegate_task.
"""

import json
import re

SCHEMA = "cashflow_fleet_dag/v1"

NODE_FIELDS = (
    "id",
    "label",
    "category",
    "prompt",
    "depends_on",
    "write_scope",
    "role",
)

ROLES = ("build", "baseline", "verify", "review")

CATEGORIES = (
    "ultrabrain",
    "deep",
    "architect",
    "unspecified-high",
    "unspecified-low",
    "quick",
    "writing",
    "visual-engineering",
    "artistry",
    "capable",
    "simple-work",
    "deep-work",
    "google-search",
    "x-search",
    "review-deep",
    "swarm",
    "forensics",
    "synthesize",
    "review-wide",
)

MARKERS = ("TASK", "DELIVERABLE", "SCOPE", "VERIFY", "STOP WHEN")

ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]*$")

MAX_NODES = 48
MAX_SPAWN_DEPTH = 1
MAX_CONCURRENT_CHILDREN_MIN = 1
MAX_CONCURRENT_CHILDREN_MAX = 10
REPAIR_BUDGET = 2


def load_graph(path):
    """Read the JSON graph at *path* and return it as a dict.

    Raises ValueError when the file cannot be read or its JSON is not a
    single object.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            graph = json.load(handle)
    except OSError as exc:
        raise ValueError(f"cannot read graph {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"graph {path} is not valid JSON: {exc}") from exc
    if not isinstance(graph, dict):
        raise ValueError(
            f"graph {path} must be a JSON object, got {type(graph).__name__}"
        )
    return graph


def _deps(node):
    depends_on = node.get("depends_on")
    return depends_on if isinstance(depends_on, list) else []


def _find_cycles(nodes_by_id, problems):
    """Append one problem per cycle, naming its members."""
    color = {node_id: 0 for node_id in nodes_by_id}
    stack = []
    reported = set()

    def visit(node_id):
        color[node_id] = 1
        stack.append(node_id)
        for dep in _deps(nodes_by_id[node_id]):
            if not isinstance(dep, str) or dep not in nodes_by_id or dep == node_id:
                continue
            if color[dep] == 1:
                cycle = stack[stack.index(dep):]
                key = tuple(sorted(set(cycle)))
                if key not in reported:
                    reported.add(key)
                    problems.append(
                        "cycle detected among nodes: " + ", ".join(sorted(cycle))
                    )
            elif color[dep] == 0:
                visit(dep)
        stack.pop()
        color[node_id] = 2

    for node_id in nodes_by_id:
        if color[node_id] == 0:
            visit(node_id)


def _transitive_dependencies(nodes_by_id):
    """Return {node_id: set of transitive dependency ids} for a flat graph."""
    memo = {}

    def visit(node_id, ancestors):
        if node_id in memo:
            return memo[node_id]
        result = set()
        for dep in _deps(nodes_by_id[node_id]):
            if not isinstance(dep, str) or dep not in nodes_by_id:
                continue
            if dep in ancestors:
                continue
            result.add(dep)
            result.update(visit(dep, ancestors | {node_id}))
        memo[node_id] = result
        return result

    for node_id in nodes_by_id:
        visit(node_id, frozenset())
    return memo


def _check_scope_sharing(nodes_by_id, problems):
    """Fail when two independent nodes write the same scope entry."""
    owners = {}
    for node_id, node in nodes_by_id.items():
        scope = node.get("write_scope")
        if not isinstance(scope, list):
            continue
        for entry in scope:
            if isinstance(entry, str) and entry:
                owners.setdefault(entry, []).append(node_id)
    if len(owners) < 2:
        return
    dependencies = _transitive_dependencies(nodes_by_id)
    for entry, node_ids in owners.items():
        for index, owner in enumerate(node_ids):
            for other in node_ids[index + 1:]:
                if owner == other:
                    continue
                if other in dependencies.get(owner, set()):
                    continue
                if owner in dependencies.get(other, set()):
                    continue
                problems.append(
                    f"nodes {owner!r} and {other!r} share write_scope entry "
                    f"{entry!r} without one depending on the other"
                )


def _check_nodes(nodes, problems):
    """Append one problem per malformed node and return the id map."""
    nodes_by_id = {}
    seen_ids = set()

    for index, node in enumerate(nodes):
        if not isinstance(node, dict):
            problems.append(
                f"node at index {index} must be an object, got {type(node).__name__}"
            )
            continue

        node_id = node.get("id")
        if not isinstance(node_id, str) or not ID_PATTERN.match(node_id):
            problems.append(
                f"node at index {index} has id {node_id!r}, expected a string "
                f"matching {ID_PATTERN.pattern}"
            )
        elif node_id in seen_ids:
            problems.append(f"duplicate node id {node_id!r}")
        else:
            seen_ids.add(node_id)
            nodes_by_id[node_id] = node

        missing = [field for field in NODE_FIELDS if field not in node]
        if missing:
            problems.append(
                f"node {node_id!r} is missing required field(s): "
                + ", ".join(missing)
            )

        if "role" in node and node["role"] not in ROLES:
            problems.append(
                f"node {node_id!r} has role {node['role']!r}, expected one of "
                + ", ".join(ROLES)
            )

        if "category" in node and node["category"] not in CATEGORIES:
            problems.append(
                f"node {node_id!r} has category {node['category']!r}, expected "
                "one of " + ", ".join(CATEGORIES)
            )

        # depends_on is checked after every id is known, so a node may reference
        # a node that is declared later in the list.

        if "prompt" in node:
            prompt = node["prompt"]
            if not isinstance(prompt, str):
                problems.append(f"node {node_id!r} prompt must be a string")
            else:
                for marker in MARKERS:
                    if marker not in prompt:
                        problems.append(
                            f"node {node_id!r} prompt is missing marker {marker!r}"
                        )
                if "delegate_task" in prompt:
                    problems.append(
                        f"node {node_id!r} prompt must not name delegate_task "
                        "in this flat graph"
                    )

        if "write_scope" in node:
            scope = node["write_scope"]
            if not isinstance(scope, list) or not scope:
                problems.append(
                    f"node {node_id!r} write_scope must be a non-empty list"
                )
            elif not all(isinstance(entry, str) and entry for entry in scope):
                problems.append(
                    f"node {node_id!r} write_scope entries must be non-empty strings"
                )

    # Dependency references are checked against the full id set so a node may
    # depend on a node declared later in the list.
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_id = node.get("id")
        if not isinstance(node_id, str) or not ID_PATTERN.match(node_id):
            continue
        if "depends_on" not in node:
            continue
        depends_on = node["depends_on"]
        if not isinstance(depends_on, list):
            problems.append(
                f"node {node_id!r} depends_on must be a list, got "
                f"{type(depends_on).__name__}"
            )
            continue
        for dep in depends_on:
            if not isinstance(dep, str):
                problems.append(
                    f"node {node_id!r} depends_on contains the "
                    f"non-string entry {dep!r}"
                )
            elif dep == node_id:
                problems.append(f"node {node_id!r} depends on itself")
            elif dep not in seen_ids:
                problems.append(
                    f"node {node_id!r} depends on unknown node {dep!r}"
                )

    _find_cycles(nodes_by_id, problems)
    _check_scope_sharing(nodes_by_id, problems)
    return nodes_by_id


def _check_limits(limits, problems):
    max_spawn_depth = limits.get("max_spawn_depth")
    if max_spawn_depth != MAX_SPAWN_DEPTH:
        problems.append(
            "limits.max_spawn_depth must be 1 for a flat graph, got "
            f"{max_spawn_depth!r}"
        )

    max_concurrent_children = limits.get("max_concurrent_children")
    if (
        isinstance(max_concurrent_children, bool)
        or not isinstance(max_concurrent_children, int)
        or not MAX_CONCURRENT_CHILDREN_MIN
        <= max_concurrent_children
        <= MAX_CONCURRENT_CHILDREN_MAX
    ):
        problems.append(
            "limits.max_concurrent_children must be an int from 1 to 10, got "
            f"{max_concurrent_children!r}"
        )

    repair_budget = limits.get("repair_budget")
    if repair_budget != REPAIR_BUDGET:
        problems.append(
            f"limits.repair_budget must be {REPAIR_BUDGET}, got {repair_budget!r}"
        )


def validate_graph(graph):
    """Return a list of human readable problems, empty when the graph is valid."""
    if not isinstance(graph, dict):
        return [
            f"graph root must be a JSON object, got {type(graph).__name__}"
        ]

    problems = []

    if graph.get("schema") != SCHEMA:
        problems.append(
            f"schema must be {SCHEMA!r}, got {graph.get('schema')!r}"
        )

    for key in ("run", "name", "goal", "limits", "nodes"):
        if key not in graph:
            problems.append(f"graph is missing required key {key!r}")

    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        problems.append("graph 'nodes' must be a list")
        nodes = []

    limits = graph.get("limits")
    if isinstance(limits, dict):
        _check_limits(limits, problems)
    else:
        problems.append("graph 'limits' must be an object")

    _check_nodes(nodes, problems)

    if len(nodes) > MAX_NODES:
        problems.append(
            f"graph has {len(nodes)} nodes, the maximum is {MAX_NODES}"
        )

    return problems


def spawn_depth_is_flat(graph):
    """True when no prompt names delegate_task and max_spawn_depth is 1."""
    if not isinstance(graph, dict):
        return False
    limits = graph.get("limits")
    if not isinstance(limits, dict):
        return False
    if limits.get("max_spawn_depth") != MAX_SPAWN_DEPTH:
        return False
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return False
    for node in nodes:
        if not isinstance(node, dict):
            continue
        prompt = node.get("prompt")
        if isinstance(prompt, str) and "delegate_task" in prompt:
            return False
    return True