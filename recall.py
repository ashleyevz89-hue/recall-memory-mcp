#!/usr/bin/env python3
"""
recall.py — Rook's relevance-gated procedural memory, as a callable tool.

  python harness-memory/recall.py "about to edit server.js"   # what should I know?
  python harness-memory/recall.py --prune                      # what's stale / never used?

Improvements over v2:
  - source weighting (real rules/state content outranks index pointers)
  - recency-aware ranking for dated state blocks (decay with age)
  - self-pruning report: chunks never retrieved across a query battery = archive candidates
"""
import re, math, sys, datetime, pathlib
from collections import Counter

STOP = set(("the a an and or of to in is it for on with that this be are as at by we i "
    "you your our not no do does did has have had will would can could should if then else "
    "when what which who how why into from than them they their there here only every each "
    "any all so but very just like use used using more most less never always must should day "
    "are was were our this that new now").split())
SRC_W = {"rule": 1.15, "state": 1.0, "index": 0.45}

def tokens(t):
    return [w for w in re.findall(r"[a-z0-9][a-z0-9_.+-]{2,}", t.lower()) if w not in STOP]

def date_of(s):
    m = re.search(r"(20\d\d)-(\d\d)-(\d\d)", s)
    return datetime.date(int(m[1]), int(m[2]), int(m[3])) if m else None

def sections(path, sep):
    p = pathlib.Path(path)
    return [(h.strip(), b.strip()) for h, _, b in
            (part.partition("\n") for part in re.split(sep, p.read_text(encoding="utf-8"))[1:])] if p.exists() else []

chunks = []
for h, b in sections(".claude/rules/anti-paperclip.md", r"\n###\s+Rule\s+"):
    f = h + "\n" + b
    chunks.append({"source": "rule", "heading": h, "text": b[:200], "chars": len(f), "terms": tokens(f), "date": None})
for path, label in [("memory/state.md", "state"), ("memory/INDEX.md", "index")]:
    for h, b in sections(path, r"\n##\s+"):
        d = date_of(h)
        for para in re.split(r"\n\s*\n|\n(?=[-|*] )", b):
            para = para.strip()
            if len(para) < 50: continue
            chunks.append({"source": label, "heading": h, "text": para, "chars": len(para),
                           "terms": tokens(h + " " + para), "date": d})

newest = max([c["date"] for c in chunks if c["date"]], default=None)
N = len(chunks)
df = Counter()
for c in chunks:
    for t in set(c["terms"]): df[t] += 1
avgdl = sum(len(c["terms"]) for c in chunks) / max(N, 1)
idf = {t: math.log(1 + (N - df[t] + 0.5) / (df[t] + 0.5)) for t in df}

def recency(c):
    if not c["date"] or not newest: return 1.0
    age = (newest - c["date"]).days
    return 1.0 + 0.6 * math.exp(-age / 45.0)

def score(c, q, k1=1.5, b=0.75):
    tf = Counter(c["terms"]); dl = len(c["terms"]); s = 0.0
    for t in q:
        f = tf.get(t, 0)
        if f: s += idf.get(t, 0) * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / avgdl))
    return s * SRC_W[c["source"]] * recency(c)

def recall(query, k=4):
    q = set(tokens(query))
    ranked = sorted(((score(c, q), c) for c in chunks), key=lambda x: -x[0])
    return [(s, c) for s, c in ranked[:k] if s > 0]

ALL = sum(c["chars"] for c in chunks) // 4
CORE = 175  # latest snapshot, always-on

if "--prune" in sys.argv:
    battery = ["edit server.js with Edit tool", "send cold outreach emails to customers",
        "write website hero copy and meta", "supabase query super admin maybeSingle",
        "the user keep building late", "deploy html page inline javascript", "lap 3d walkaround decision",
        "cold outreach campaign outbound status", "current mrr priority", "voice assistant voice booking",
        "scrape a website for data", "admin console super admin", "git deploy marketing site",
        "demo seed reseed customers", "payment billing webhook activation", "no em dash site copy"]
    used = set()
    for qq in battery:
        for _, c in recall(qq, 5): used.add(id(c))
    cold = [c for c in chunks if id(c) not in used]
    cold_tok = sum(c["chars"] for c in cold) // 4
    stale = [c for c in chunks if c["source"] == "state" and c["date"] and newest and (newest - c["date"]).days > 30]
    stale_tok = sum(c["chars"] for c in stale) // 4
    print(f"Corpus: {N} chunks, ~{ALL:,} tokens.")
    print(f"COLD chunks (never retrieved across {len(battery)} representative tasks): {len(cold)}  (~{cold_tok:,} tokens) -> archive candidates")
    print(f"STALE state paragraphs (older than 30 days vs newest {newest}): {len(stale)}  (~{stale_tok:,} tokens) -> consolidate/summarise")
    print(f"\nArchiving the cold set alone would shrink the live corpus by ~{cold_tok*100//ALL}%.")
    sys.exit(0)

queries = sys.argv[1:] or [
    "about to edit server.js with the Edit tool to add a route",
    "what did we decide about the Lap 3D walkaround product",
    "status of the cold outreach customer email campaign and outbound",
]
for q in queries:
    hits = recall(q, 4)
    rt = sum(c["chars"] for _, c in hits) // 4
    pct = 100 - (CORE + rt) * 100 // ALL
    print(f"\nTASK: {q}")
    for s, c in hits:
        print(f"   -> [{c['source']:5}] {c['heading'][:38]:38}  {c['text'][:48]!r}")
    print(f"   load: core ~{CORE} + ~{rt} = ~{CORE+rt} tokens  vs ~{ALL:,}  ({pct}% less)")
