#!/usr/bin/env python3
"""
recall-memory MCP server: relevance-gated, self-improving procedural memory for agents.

Tools:
  recall(task, k)              -> the lessons/state relevant to the task (each with a check)
  learn(title, body, check)    -> turn a failure/insight into a retrievable lesson
  memory_audit()               -> how much loaded memory is never used / is stale
  prune()                      -> retire learned lessons never retrieved (usage-based)
  consolidate()                -> flag near-duplicate lessons to merge
  reindex()                    -> rebuild the index after memory files change

Run:  RECALL_MEMORY_ROOT=/path/to/agent/repo python mcp_server.py
"""
from mcp.server.fastmcp import FastMCP
import recall_core

mcp = FastMCP("recall-memory")


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
def recall(task: str, k: int = 4) -> dict:
    """Retrieve only the lessons and state relevant to TASK, instead of loading all memory.

    Call before a non-trivial action (editing a file, sending a message, deploying, querying
    a database, publishing a repo). Returns the few hard-won lessons that apply, each with an
    actionable `check`, plus the tokens saved versus loading everything.

    Args:
        task: short description of what you are about to do.
        k: how many relevant lessons to return (default 4).
    """
    return recall_core.recall(task, max(1, min(k, 12)))


@mcp.tool(annotations={"readOnlyHint": False, "idempotentHint": False, "openWorldHint": False})
def learn(title: str, body: str, check: str = "") -> dict:
    """Turn a failure or insight into a retrievable lesson, closing the self-improvement loop.

    After something goes wrong (or you discover a non-obvious rule), record it so future
    `recall` calls surface it at the right moment.

    Args:
        title: short imperative summary of the lesson.
        body: what happened and why, in a few sentences.
        check: a concrete verification step to run next time this situation arises.
    """
    return recall_core.learn(title, body, check)


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
def memory_audit() -> dict:
    """Audit memory for dead weight: how many chunks are never retrieved (archive candidates) and how much is stale."""
    return recall_core.audit()


@mcp.tool(annotations={"readOnlyHint": False, "idempotentHint": True, "openWorldHint": False})
def prune() -> dict:
    """Retire learned lessons that have never been retrieved (usage-based self-pruning). Returns retired + kept."""
    return recall_core.prune()


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
def consolidate() -> dict:
    """Flag near-duplicate learned lessons (by trigger overlap) as merge candidates."""
    return recall_core.consolidate()


@mcp.tool(annotations={"readOnlyHint": False, "idempotentHint": True, "openWorldHint": False})
def reindex() -> dict:
    """Rebuild the memory index from the source files. Use after the memory files change."""
    return recall_core.build()


@mcp.tool(annotations={"readOnlyHint": False, "idempotentHint": True, "openWorldHint": False})
def maintain(min_age_days: int = 14) -> dict:
    """One self-maintenance pass: audit dead weight, safely retire old-unused lessons,
    flag near-duplicate lessons to merge. Safe to run on a schedule or at session wrap."""
    return recall_core.maintain(min_age_days)


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
def preflight(task: str, k: int = 4) -> dict:
    """Pre-action checklist for TASK, distilled from the agent's rules and learned lessons.

    Call right before doing something non-trivial. Returns the specific things to verify so
    the agent acts correctly the first time, instead of re-reading rule prose.
    """
    return recall_core.preflight(task, max(1, min(k, 8)))


if __name__ == "__main__":
    mcp.run()
