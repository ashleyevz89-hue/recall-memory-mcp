# recall-memory-mcp

Relevance-gated **procedural memory** for AI agents, as an MCP server.

Most agent-memory tools remember *facts* (what was said, user preferences, conversation history). This one stores the *lessons an agent has learned* and surfaces **only the ones relevant to the task at hand**, so the agent stops loading its entire accumulated history into context on every run.

## The problem

A long-running agent accretes memory: rules it has learned, state, notes. The common pattern is to load all of it into context every session. That gets expensive, slows the agent down, and (the part people miss) **drowns the current truth in stale history**, so the agent starts drifting back to old, superseded decisions.

## Results (dogfooded on a real 64-day production agent)

Measured on a real agent whose rules + state + index were loaded in full every session:

- **~91,000 tokens** loaded every session.
- With relevance-gating: **a few hundred tokens** per task (a current-state core + only the lessons that apply). **About a 99% cut.**
- The self-pruning audit found that **~90% of the loaded memory was never retrieved** across a battery of representative tasks. Dead weight.

The drift problem disappeared, because stale history only surfaces when a task is actually about it.

## What it does

Three tools:

- `recall(task, k)` — returns only the lessons and state relevant to what you are about to do, plus the tokens saved versus loading everything. Call it before a non-trivial action.
- `memory_audit()` — reports how much loaded memory is never used (archive candidates) and how much is stale.
- `reindex()` — rebuilds the index after the memory files change.

## How it works

- Chunks the agent's markdown memory (rules whole; state and index at paragraph level).
- Ranks with **BM25** (length-normalised, so big stale blocks do not dominate).
- **Source-weighting** so real rules and state outrank index pointers.
- **Recency** so current decisions surface over superseded ones.
- A **self-pruning** pass that flags chunks never retrieved across representative tasks.

It is keyword/BM25 today (works well when lessons have distinctive vocabulary). Embeddings are on the roadmap.

## Install and use

```bash
pip install mcp
```

Point it at your agent's repo and run it as a stdio MCP server:

```bash
RECALL_MEMORY_ROOT=/path/to/your/agent/repo python mcp_server.py
```

By default it indexes `.claude/rules/anti-paperclip.md`, `memory/state.md`, and `memory/INDEX.md` relative to `RECALL_MEMORY_ROOT`. Edit the source list in `recall_core.py` to match your layout (configurable sources are on the roadmap).

Quick CLI without the MCP runtime:

```bash
RECALL_MEMORY_ROOT=/path/to/repo python recall.py "about to edit server.js"
RECALL_MEMORY_ROOT=/path/to/repo python recall.py --prune
```

## Status and roadmap

This is **v0.1**: the retrieval and audit core, working and verified. It deliberately does the thing the fact-memory tools (Mem0, Zep, Letta, Cognee) do not: procedural, relevance-gated, self-pruning memory of *how to do the work*.

Ahead:
- Embeddings for semantic retrieval.
- A learning intake and self-improvement loop (failures auto-become lessons and evals; propose, validate, prune).
- Behavioural model-diffing on new model releases.
- Configurable sources and federation (shareable lessons across agents).

## License

MIT.
