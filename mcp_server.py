#!/usr/bin/env python3
"""
recall-memory MCP server.

Gives any agent relevance-gated procedural memory: it loads only the lessons and
state relevant to the current task instead of dumping its whole memory into context.

Tools:
  recall(task, k)   -> the lessons/state relevant to what you are about to do
  memory_audit()    -> how much loaded memory is never used / is stale (archive candidates)
  reindex()         -> rebuild the index after the memory files change

Run:  RECALL_MEMORY_ROOT=/path/to/agent/repo python harness-memory/mcp_server.py
Configure in an MCP client as a stdio server pointing at this file.
"""
from mcp.server.fastmcp import FastMCP
import recall_core

mcp = FastMCP("recall-memory")


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
def recall(task: str, k: int = 4) -> dict:
    """Retrieve only the lessons and state relevant to TASK, instead of loading all memory.

    Call this before doing something non-trivial (editing a file, sending a message,
    deploying, querying the database) to get the few hard-won lessons that apply, plus
    the token cost saved versus loading everything.

    Args:
        task: a short description of what you are about to do (e.g. "edit server.js with the Edit tool").
        k: how many relevant memory chunks to return (default 4).

    Returns: {task, loaded_tokens, full_corpus_tokens, reduction_pct, lessons[]}.
    """
    return recall_core.recall(task, max(1, min(k, 12)))


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
def memory_audit() -> dict:
    """Audit the agent's memory for dead weight.

    Reports how many chunks are never retrieved across a battery of representative tasks
    (archive candidates) and how much state is stale, so the memory can be pruned.

    Returns: {corpus_chunks, corpus_tokens, cold_chunks, cold_tokens, stale_state_chunks,
              stale_tokens, archivable_pct}.
    """
    return recall_core.audit()


@mcp.tool(annotations={"readOnlyHint": False, "idempotentHint": True, "openWorldHint": False})
def reindex() -> dict:
    """Rebuild the memory index from the source markdown files. Use after memory changes.

    Returns: {chunks, corpus_tokens}.
    """
    return recall_core.build()


if __name__ == "__main__":
    mcp.run()
