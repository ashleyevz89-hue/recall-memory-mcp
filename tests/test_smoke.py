#!/usr/bin/env python3
"""Self-contained smoke test: builds a tiny fake agent repo in a tempdir and exercises
the full lifecycle (recall / preflight / learn / maintain). No external deps, no real data.

    python3 tests/test_smoke.py     # exit 0 = pass
"""
import os, sys, json, tempfile, pathlib

ROOT = tempfile.mkdtemp(prefix="recall-demo-")
R = pathlib.Path(ROOT)
(R / ".claude" / "rules").mkdir(parents=True)
(R / "memory").mkdir(parents=True)

# a tiny, generic rulebook in the expected "### Rule N: Title / **The hard rule:**" shape
(R / ".claude" / "rules" / "anti-paperclip.md").write_text("""
### Rule 1: Validate Before You Deploy
**The hard rule:** before you deploy to production, run the full test suite and confirm zero failures.

### Rule 2: Never Commit Secrets
**The hard rule:** load API keys and tokens from environment variables; never commit a secret to the repository.

### Rule 3: Keep Migrations Reversible
**The hard rule:** every database migration must ship with a tested down-migration before you apply it.
""", encoding="utf-8")
(R / "memory" / "state.md").write_text(
    "## Current state\n\nThe project is in beta. Priority is reliability over new features.\n", encoding="utf-8")
(R / "memory" / "INDEX.md").write_text(
    "## Index\n\n- deploy rules live in anti-paperclip.md\n", encoding="utf-8")

os.environ["RECALL_MEMORY_ROOT"] = ROOT
os.environ["RECALL_FAST"] = "1"   # keyword-only, no embedding download, for a fast offline test
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import recall_core as rc

fails = []
def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "  (" + detail + ")"))
    if not cond: fails.append(name)

# recall returns relevant content + a real token reduction
r = rc.recall("about to deploy the service to production", 3)
check("recall returns lessons", bool(r["lessons"]), str(r))
check("recall reports a token reduction", r["reduction_pct"] >= 0, str(r["reduction_pct"]))

# preflight surfaces the matching guardrail as an actionable check
pf = rc.preflight("deploy to production", 3)["checklist"]
blob = " ".join((c["from"] + " " + c["check"]).lower() for c in pf)
check("preflight surfaces the deploy guardrail", "test suite" in blob, str(pf))

# preflight stays quiet on an unrelated benign action
quiet = rc.preflight("what time is the lunch break", 3)["checklist"]
check("preflight is silent on irrelevant input", quiet == [], str(quiet))

# learn -> recall round trip
rc.learn("Back up the cache before a schema change",
         "We once lost the warm cache during a schema change and rebuilt slowly.",
         "Snapshot the cache file before altering the schema.")
hits = rc.recall("changing the database schema safely", 5)["lessons"]
check("a learned lesson becomes retrievable",
      any("cache" in (h["heading"] + h["snippet"]).lower() for h in hits), str(hits))

# maintain() runs a clean self-maintenance pass
m = rc.maintain()
check("maintain() returns a report", set(["pruned", "kept", "merge_candidates"]) <= set(m), str(m))

# --- configurable sources: point recall at a custom layout via recall.sources.json -----
(R / "knowledge").mkdir(exist_ok=True)
(R / "knowledge" / "playbook.md").write_text(
    "### Rule 1: Rotate Credentials On A Schedule\n"
    "**The hard rule:** rotate every production credential at least quarterly and after any suspected exposure.\n",
    encoding="utf-8")
import json as _json
(R / "recall.sources.json").write_text(_json.dumps({
    "rules": [{"path": "knowledge/playbook.md", "split": r"\n###\s+Rule\s+"}],
    "paragraphs": [],
    "skills_dir": None,
}), encoding="utf-8")
rc.SOURCES = rc._load_sources()
rc.build()
pf2 = rc.preflight("rotate a production credential", 3)["checklist"]
blob2 = " ".join((x["from"] + " " + x["check"]).lower() for x in pf2)
check("custom recall.sources.json is indexed", "quarterly" in blob2, str(pf2))
check("old default sources are no longer indexed",
      not any("deploy" in (x["from"] + x["check"]).lower() for x in pf2), str(pf2))

print("\n%d checks failed" % len(fails))
sys.exit(1 if fails else 0)
