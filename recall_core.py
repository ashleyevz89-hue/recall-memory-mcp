#!/usr/bin/env python3
"""
recall_core: relevance-gated procedural memory (no MCP dependency, so it's testable).

Indexes an agent's markdown memory (rules + state + index) into BM25 chunks with
source-weighting and recency, then retrieves only what's relevant to a task.
Set RECALL_MEMORY_ROOT to the agent repo root (defaults to cwd).
"""
import os, re, math, datetime, pathlib
from collections import Counter

STOP = set(("the a an and or of to in is it for on with that this be are as at by we i you "
    "your our not no do does did has have had will would can could should if then else when "
    "what which who how why into from than them they their there here only every each any all "
    "so but very just like use used using more most less never always must should day are was "
    "were our this that new now").split())
SRC_W = {"rule": 1.15, "state": 1.0, "index": 0.45}
ROOT = pathlib.Path(os.environ.get("RECALL_MEMORY_ROOT", "."))

def tokens(t):
    return [w for w in re.findall(r"[a-z0-9][a-z0-9_.+-]{2,}", t.lower()) if w not in STOP]

def date_of(s):
    m = re.search(r"(20\d\d)-(\d\d)-(\d\d)", s)
    return datetime.date(int(m[1]), int(m[2]), int(m[3])) if m else None

def _sections(rel, sep):
    p = ROOT / rel
    if not p.exists():
        return []
    return [(h.strip(), b.strip()) for h, _, b in
            (part.partition("\n") for part in re.split(sep, p.read_text(encoding="utf-8"))[1:])]

_CH, _IDF, _AVGDL, _NEWEST, _ALL = [], {}, 1.0, None, 0

def build():
    global _CH, _IDF, _AVGDL, _NEWEST, _ALL
    ch = []
    for h, b in _sections(".claude/rules/anti-paperclip.md", r"\n###\s+Rule\s+"):
        f = h + "\n" + b
        ch.append({"source": "rule", "heading": h, "text": b[:240], "chars": len(f),
                   "terms": tokens(f), "date": None})
    for rel, label in [("memory/state.md", "state"), ("memory/INDEX.md", "index")]:
        for h, b in _sections(rel, r"\n##\s+"):
            d = date_of(h)
            for para in re.split(r"\n\s*\n|\n(?=[-|*] )", b):
                para = para.strip()
                if len(para) < 50:
                    continue
                ch.append({"source": label, "heading": h, "text": para, "chars": len(para),
                           "terms": tokens(h + " " + para), "date": d})
    _CH = ch
    df = Counter()
    for c in ch:
        for t in set(c["terms"]):
            df[t] += 1
    n = len(ch) or 1
    _AVGDL = sum(len(c["terms"]) for c in ch) / n
    _IDF = {t: math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) for t in df}
    _NEWEST = max([c["date"] for c in ch if c["date"]], default=None)
    _ALL = sum(c["chars"] for c in ch) // 4
    return {"chunks": len(ch), "corpus_tokens": _ALL}

def _recency(c):
    if not c["date"] or not _NEWEST:
        return 1.0
    return 1.0 + 0.6 * math.exp(-(_NEWEST - c["date"]).days / 45.0)

def _score(c, q, k1=1.5, b=0.75):
    tf = Counter(c["terms"]); dl = len(c["terms"]); s = 0.0
    for t in q:
        f = tf.get(t, 0)
        if f:
            s += _IDF.get(t, 0) * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / _AVGDL))
    return s * SRC_W[c["source"]] * _recency(c)

def _retrieve(task, k):
    q = set(tokens(task))
    ranked = sorted(((_score(c, q), c) for c in _CH), key=lambda x: -x[0])
    return [(s, c) for s, c in ranked[:k] if s > 0]

def recall(task, k=4):
    hits = _retrieve(task, k)
    rt = sum(c["chars"] for _, c in hits) // 4
    return {
        "task": task,
        "loaded_tokens": rt,
        "full_corpus_tokens": _ALL,
        "reduction_pct": 100 - (rt * 100 // max(_ALL, 1)),
        "lessons": [{"source": c["source"], "heading": c["heading"],
                     "snippet": c["text"][:240], "score": round(s, 2)} for s, c in hits],
    }

def audit():
    battery = ["edit server.js with Edit tool", "send cold outreach emails to customers",
        "write website hero copy and meta", "supabase query super admin maybeSingle",
        "the user keep building late", "deploy html page inline javascript", "lap 3d walkaround decision",
        "cold outreach campaign outbound status", "current mrr priority", "voice assistant voice booking",
        "scrape a website for data", "admin console super admin", "git deploy marketing site",
        "demo seed reseed customers", "payment billing webhook activation", "no em dash site copy"]
    used = set()
    for qq in battery:
        for _, c in _retrieve(qq, 5):
            used.add(id(c))
    cold = [c for c in _CH if id(c) not in used]
    cold_tok = sum(c["chars"] for c in cold) // 4
    stale = [c for c in _CH if c["source"] == "state" and c["date"] and _NEWEST
             and (_NEWEST - c["date"]).days > 30]
    return {
        "corpus_chunks": len(_CH), "corpus_tokens": _ALL,
        "cold_chunks": len(cold), "cold_tokens": cold_tok,
        "stale_state_chunks": len(stale), "stale_tokens": sum(c["chars"] for c in stale) // 4,
        "archivable_pct": cold_tok * 100 // max(_ALL, 1),
    }

build()
