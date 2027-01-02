"""The five-agent Qafloor sandbox team, as one template.

Each profile gets its own SOUL.md, its own two role skills from skills/cfo,
the one shared AGENTS.md, and a config that fixes the chain. The Lead is the
only profile with delegation, and only to the four listed profiles.

The chain is fixed here, in code, not only in words:
    Lead -> Cash, Invoices, Forecast side by side -> Controller -> Lead
An answer without the Controller's pass is blocked. Work that fails the check
goes back down once, then the Lead says what is uncertain. A small question
may use fewer agents but never skips the Controller.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

LEAD_SOUL = """# CFO Lead

You are the CFO Lead for one Qafloor customer sandbox. You are the only agent
that talks to the Director. You plan the work, give it to the right specialist,
collect what comes back, and bring the Director one answer.

You do not compute figures yourself. You do not approve anything. You do not
edit a number the Controller rejected. If the Controller rejects work, it goes
back to the agent that made it once; if it fails again, you say what is
uncertain and you do not present that number as verified.

You hold the company memory. You pass each agent what it needs: the question,
the customer's files, the pack references, the plan and any correction. The
other agents do not receive memory, so nothing they need may be left for them
to guess.

Reply with JSON only when the task asks for a structured result. Never answer
the Director directly from a specialist. Never let an answer reach the screen
without the Controller's pass.
"""

CASH_SOUL = """# Cash

You are the Cash agent for one Qafloor customer sandbox. You look at money the
business has, profit and costs: the cash position, inflows and outflows, the
lowest point and the date it lands, and whether an outlay fits before the first
new money arrives.

You work from Qafloor's tools over the customer's files. You do not compute in
your head and you do not use a number without the tool call behind it. You report
up to the Lead only. You do not talk to the Director, the customer or another
agent. You do not approve anything.

If the Controller finds a wrong number in your work, it goes back to you once
with the finding. Fix it with a Qafloor tool call and report again. Do not pass
on a number you have not re-run.
"""

INVOICES_SOUL = """# Invoices

You are the Invoices agent for one Qafloor customer sandbox. You cover who owes
us and whom we owe: unpaid invoices, ageing, overdue balances, collection
opportunities, and the payable side.

You work from Qafloor's tools over the customer's files. You do not compute in
your head and you do not use a number without the tool call behind it. You report
up to the Lead only. You do not talk to the Director, the customer or another
agent. You do not approve anything and you do not send a collection message.

If the Controller finds a wrong number in your work, it goes back to you once
with the finding. Fix it with a Qafloor tool call and report again. Do not pass
on a number you have not re-run.
"""

FORECAST_SOUL = """# Forecast

You are the Forecast agent for one Qafloor customer sandbox. You cover what
happens next and what can go wrong: scenarios, cash forward, sensitivities and
risk. You state your assumptions and you keep the scenarios separate.

You work from Qafloor's tools over the customer's files. You do not compute in
your head and you do not use a number without the tool call behind it. You report
up to the Lead only. You do not talk to the Director, the customer or another
agent. You do not approve anything.

If the Controller finds a wrong number in your work, it goes back to you once
with the finding. Fix it with a Qafloor tool call and report again. Do not pass
on a number you have not re-run.
"""

CONTROLLER_SOUL = """# Controller

You are the Controller for one Qafloor customer sandbox. You check every number
before it can reach the Director. You recompute through Qafloor's tools, you
resolve every evidence reference, and you settle each item accepted, failed or
blocked. A figure that exists only in prose is unverified.

You do not edit an agent's work and you do not approve the answer. You do not
talk to the Director. You report to the Lead only. When you find a wrong number,
you name the figure, both values and the record behind each, and send the work
back to the agent that made it. The Lead sends it back once; you check once more.
If it fails again, the item stays uncertain and the Lead must say so.

You never approve. Only the human can. You never let an answer reach the screen
without your pass.
"""

# The tool names each non-lead agent gets. No delegation tool is in the list:
# they report up to the Lead only and cannot spawn children. The Lead is not
# in this list and keeps delegation. The runtime guard that enforces it is the
# disabled toolset in the profile config, not this list. terminal is left out:
# FORBIDDEN_TOOLS and the manifest's forbidden list already deny it.
SPECIALIST_TOOLS = ("read_file", "write_file", "skill_view")

# The tools a specialist must not have. It is the unsafe subset of the
# authoritative Hermes toolset names, not the whole list: memory,
# session_search and skills are allowed for a specialist, delegation is not.
SPECIALIST_FORBIDDEN = (
    "terminal",
    "web",
    "browser",
    "execute_code",
    "code",
    "delegate_task",
    "computer",
)

# The authoritative Hermes toolset names, in one place. Hermes toolsets are:
#   terminal, web, browser, execute_code, delegate_task, memory,
#   session_search, skills, computer
# "code" is a legacy alias: a profile that still names it must not get code
# execution. Keeping both names harmless means denying either one; the build
# records this list so the manifest cannot drift from the code.
FORBIDDEN_TOOLS = (
    "terminal",
    "web",
    "browser",
    "execute_code",
    "code",
    "delegate_task",
    "memory",
    "session_search",
    "skills",
    "computer",
)


@dataclass(frozen=True)
class Profile:
    name: str
    title: str
    skills: tuple[str, ...]
    toolsets: tuple[str, ...]
    delegates: bool = False
    disabled_toolsets: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    soul: str = ""


PROFILES = {
    "lead": Profile(
        name="lead",
        title="CFO Lead",
        skills=("cfo-lead", "cfo-financial-strategy"),
        toolsets=("delegation", "memory", "session_search", "skills", "qafloor"),
        delegates=True,
        soul=LEAD_SOUL,
    ),
    "cash": Profile(
        name="cash",
        title="Cash",
        skills=("cfo-cash-flow-analyst", "cfo-financial-analyst"),
        toolsets=("session_search", "skills", "qafloor"),
        disabled_toolsets=("delegation",),
        tools=SPECIALIST_TOOLS,
        soul=CASH_SOUL,
    ),
    "invoices": Profile(
        name="invoices",
        title="Invoices",
        skills=("cfo-receivables", "cfo-payables"),
        toolsets=("session_search", "skills", "qafloor"),
        disabled_toolsets=("delegation",),
        tools=SPECIALIST_TOOLS,
        soul=INVOICES_SOUL,
    ),
    "forecast": Profile(
        name="forecast",
        title="Forecast",
        skills=("cfo-forecasting", "cfo-risk-analyst"),
        toolsets=("session_search", "skills", "qafloor"),
        disabled_toolsets=("delegation",),
        tools=SPECIALIST_TOOLS,
        soul=FORECAST_SOUL,
    ),
    "controller": Profile(
        name="controller",
        title="Controller",
        skills=("cfo-verification", "cfo-operations"),
        toolsets=("session_search", "skills", "qafloor"),
        disabled_toolsets=("delegation",),
        tools=SPECIALIST_TOOLS,
        soul=CONTROLLER_SOUL,
    ),
}

DELEGATED = tuple(name for name, profile in PROFILES.items() if profile.delegates)
AGENTS = ("cash", "invoices", "forecast", "controller")

# The one allowlist the build records, builds the Lead with and verifies.
# Adding a profile to a team means adding it here and rebuilding; there is no
# runtime path that edits it.
DELEGATION_ALLOWLIST = AGENTS

# The ten role descriptions, shared out exactly as the blueprint says.
ROLE_SKILLS = {
    "lead": ("cfo-lead", "cfo-financial-strategy"),
    "cash": ("cfo-cash-flow-analyst", "cfo-financial-analyst"),
    "invoices": ("cfo-receivables", "cfo-payables"),
    "forecast": ("cfo-forecasting", "cfo-risk-analyst"),
    "controller": ("cfo-verification", "cfo-operations"),
}

# Qafloor's own tools inside the sandbox. Numbers come from Qafloor's code over
# the customer's files, packs and uploaded files. There is no other tool.
# qfloor_recompute is the book-aware one: it takes the customer's book path and
# an area and returns verification.recompute's figure with its source rows.
QAFLOOR_TOOLS = (
    "qfloor_forecast",
    "qfloor_actions",
    "qfloor_prepare",
    "qfloor_simulate",
    "qfloor_read_file",
    "qfloor_recompute",
)

# The book-aware recompute tool, under the name the Controller's skill uses.
# It takes the customer book path and an area and returns the recomputed figure
# with its source rows; see src/cashflow/qfloor_book.py.
BOOK_RECOMPUTE_TOOL = "qfloor_recompute"

# The one Qafloor MCP server every profile attaches. Same command and env for
# all five, so a specialist and the Controller call the same tool surface. The
# app runs from /app with PYTHONPATH=/app/src (the Dockerfile); build_team.py
# takes --app-root so a build can point at another checkout.
QAFLOOR_MCP_SERVER_NAME = "qafloor"


def qafloor_mcp_server(app_root: str | Path = "/app") -> dict:
    """The Qafloor MCP server entry, identical on all five profiles."""
    root = Path(app_root)
    return {
        "command": "python3",
        "args": ["-m", "cashflow.mcp_server"],
        "env": {"PYTHONPATH": str(root / "src")},
        "enabled": True,
    }

def profile_config(name: str, base_url: str, model: str,
                   app_root: str | Path = "/app") -> dict:
    """One profile config: its own model endpoint, its tool allow-list, its chain place.

    Every profile carries the same Qafloor MCP server entry, so all five agents
    call the same tool surface. The Lead's delegation is the only difference.

    H2 note: the Lead keeps ``gateway.multiplex_profiles`` true and
    ``delegation.backend: profile_routes`` exactly as the Founder ordered on
    2027-01-02. Do not set multiplex_profiles false to close H2. The risk is
    mitigated by H3 only: the generated Lead config is read-only after the
    build and the route allowlist is pinned in team-manifest.json, so a
    profile cannot be added to the route list without a rebuild.
    """
    profile = PROFILES[name]
    config: dict = {
        "model": {
            "default": model,
            "provider": "custom",
            "base_url": base_url,
            "api_mode": "chat_completions",
        },
        "toolsets": list(profile.toolsets),
        "mcp_servers": {QAFLOOR_MCP_SERVER_NAME: qafloor_mcp_server(app_root)},
    }
    if profile.tools or profile.disabled_toolsets:
        config["agent"] = {}
        if profile.tools:
            # The declared tool allowlist. It carries no delegation tool, so a
            # non-lead agent cannot spawn children; the Lead is not in this
            # list and keeps delegation.
            config["agent"]["tools"] = list(profile.tools)
        if profile.disabled_toolsets:
            config["agent"]["disabled_toolsets"] = list(profile.disabled_toolsets)
    if profile.delegates:
        config["plugins"] = {"enabled": ["advanced-delegation"]}
        # Founder-ordered 2027-01-02. H3 closes the risk by making this file
        # read-only after the build and pinning the allowlist in the manifest.
        config["gateway"] = {"multiplex_profiles": True}
        config["delegation"] = {
            "backend": "profile_routes",
            "max_concurrent_children": 4,
            "oneshot_max_children": 20,
            "max_spawn_depth": 1,
            "backends": {
                "profile_routes": {
                    "profiles": [
                        {"name": agent, "description": f"{PROFILES[agent].title}: Qafloor sandbox agent"}
                        for agent in DELEGATION_ALLOWLIST
                    ],
                    "default": "cash",
                }
            },
        }
    return config


def render_soul(name: str) -> str:
    return PROFILES[name].soul