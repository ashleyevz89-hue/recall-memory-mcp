#!/usr/bin/env python3
"""
recall_core: a complete relevance-gated, self-improving procedural memory (no MCP dep).

Lifecycle:
  recall(task)        -> only the lessons relevant to the task (each with an actionable check), cheaply
  learn(title, body)  -> turn a failure/insight into a retrievable lesson (closes the loop)
  audit()             -> how much memory is dead weight
  prune()             -> retire learned lessons that are never retrieved (usage-based)
  consolidate()       -> flag near-duplicate lessons to merge
Configure with RECALL_MEMORY_ROOT (repo root) and optionally RECALL_LEARNED_PATH.
"""
import os, re, math, json, datetime, pathlib, pickle, hashlib
from collections import Counter
if os.environ.get("RECALL_FAST"):
    semantic = None          # hook/preflight path: skip numpy+model2vec import (~160ms) entirely
else:
    try:
        import semantic
    except Exception:
        semantic = None

STOP = set(("the a an and or of to in is it for on with that this be are as at by we i you "
    "your our not no do does did has have had will would can could should if then else when "
    "what which who how why into from than them they their there here only every each any all "
    "so but very just like use used using more most less never always must should day are was "
    "were our this that new now").split())
SRC_W = {"rule": 1.15, "state": 1.0, "log": 0.9, "index": 0.45, "learned": 1.35, "skill": 1.25}
# Generic procedural words that carry little task-identity. They survive STOP (some are
# legitimately searchable) but inflate noise (e.g. "gardening TASK" matching task-rules).
# Down-weighted in scoring so distinctive terms (file names, identifiers, keywords) dominate.
GENERIC = set(("task tasks thing things stuff item items job jobs action actions step steps "
    "doing general random unrelated misc today something anything someone work works "
    "file files read reading look looking tool tools").split())
GENERIC_W = 0.2
# Preflight precision is gated by concept-overlap (corpus-independent) plus a score floor.
# Floor default 0 -> rely on the overlap gate, which generalises across corpus sizes;
# the old hardcoded 4.0 was calibrated to one corpus and broke on small ones. Both tunable.
PREFLIGHT_FLOOR = float(os.environ.get("RECALL_PREFLIGHT_FLOOR", "0"))
PREFLIGHT_OVERLAP_MIN = int(os.environ.get("RECALL_OVERLAP_MIN", "2"))
ROOT = pathlib.Path(os.environ.get("RECALL_MEMORY_ROOT", "."))
LEARNED = pathlib.Path(os.environ.get("RECALL_LEARNED_PATH", str(ROOT / "harness-memory" / "learned.json")))
ARCHIVE = LEARNED.with_name("learned_archive.json")
TODAY = str(datetime.date.today())

# Indexed sources are configurable: drop a recall.sources.json in RECALL_MEMORY_ROOT to
# override the layout; otherwise these defaults (the .claude/rules + memory/ convention)
# are used, so existing setups are unchanged.
DEFAULT_SOURCES = {
    "rules": [{"path": ".claude/rules/anti-paperclip.md", "split": r"\n###\s+Rule\s+"}],
    "paragraphs": [
        {"path": "memory/state.md", "label": "state", "split": r"\n##\s+"},
        {"path": "memory/session-log.md", "label": "log", "split": r"\n##\s+"},
        {"path": "memory/INDEX.md", "label": "index", "split": r"\n##\s+"},
    ],
    "skills_dir": ".claude/skills",
    "weights": {},
}

def _load_sources():
    cfg = ROOT / "recall.sources.json"
    if cfg.exists():
        try:
            return {**DEFAULT_SOURCES, **json.loads(cfg.read_text(encoding="utf-8"))}
        except Exception:
            pass
    return DEFAULT_SOURCES

SOURCES = _load_sources()
SRC_W.update(SOURCES.get("weights", {}))

def tokens(t):
    return [w for w in re.findall(r"[a-z0-9][a-z0-9_.+-]{2,}", t.lower()) if w not in STOP]

def date_of(s):
    m = re.search(r"(20\d\d)-(\d\d)-(\d\d)", s)
    return datetime.date(int(m[1]), int(m[2]), int(m[3])) if m else None

RULE_CHECKS = {}
_rcp = ROOT / "harness-memory" / "rule_checks.json"
if _rcp.exists():
    try:
        RULE_CHECKS = json.loads(_rcp.read_text(encoding="utf-8"))
    except Exception:
        RULE_CHECKS = {}

def _rule_check(h, b):
    m = re.match(r"([0-9]+[a-z]?)", h.strip())
    if m:
        c = RULE_CHECKS.get("rule-" + m.group(1))
        if c:
            return c
    return _extract_check(b)

def _extract_check(body):
    """Pull the concrete 'do this' from a rule body, to surface as an actionable check."""
    for marker in ("**The hard rule", "**The procedural rule", "**The verification rule", "**The new hard rule"):
        i = body.find(marker)
        if i >= 0:
            txt = body[i + len(marker):]
            ends = [txt.find("\n\n"), txt.find("**The ", 3), txt.find("**Specifically", 3),
                    txt.find("**Why", 3), txt.find("\nBanked", 3)]
            ends = [e for e in ends if e > 0]
            end = min(ends) if ends else len(txt)
            return txt[:end].lstrip(":* ").strip()[:280]
    return ""

def _sections(rel, sep):
    p = ROOT / rel
    if not p.exists():
        return []
    # prepend a newline so a heading at byte 0 (file starts with the first section) is caught
    return [(h.strip(), b.strip()) for h, _, b in
            (part.partition("\n") for part in re.split(sep, "\n" + p.read_text(encoding="utf-8"))[1:])]

def _load_learned():
    return json.loads(LEARNED.read_text(encoding="utf-8")) if LEARNED.exists() else []

def _save_learned(data):
    LEARNED.parent.mkdir(parents=True, exist_ok=True)
    LEARNED.write_text(json.dumps(data, indent=2), encoding="utf-8")

_CH, _IDF, _AVGDL, _NEWEST, _ALL = [], {}, 1.0, None, 0
_EMB = None

def _ensure_emb():
    global _EMB
    if os.environ.get("RECALL_FAST"):
        return False
    if _EMB is None and semantic and semantic.available():
        try:
            _EMB = semantic.embed([c['heading'] + ' ' + c['text'] for c in _CH])
        except Exception:
            _EMB = False
    return _EMB

def _index_skills():
    out = []
    sd = SOURCES.get("skills_dir")
    if not sd:
        return out
    sk = ROOT / sd
    if not sk.exists():
        return out
    for d in sorted([x for x in sk.iterdir() if x.is_dir()]):
        f = d / "SKILL.md"
        if not f.exists():
            continue
        txt = f.read_text(encoding="utf-8")[:1500]
        nm = re.search(r"name:\s*(.+)", txt)
        dm = re.search(r"description:\s*(.+)", txt)
        name = (nm.group(1).strip() if nm else d.name)
        desc = (dm.group(1).strip() if dm else "")[:320]
        out.append((name, desc))
    return out

def build():
    global _CH, _IDF, _AVGDL, _NEWEST, _ALL
    ch = []
    for entry in SOURCES.get("rules", []):
        for h, b in _sections(entry["path"], entry.get("split", r"\n###\s+Rule\s+")):
            f = h + "\n" + b
            ch.append({"source": "rule", "heading": h, "text": b[:240], "chars": len(f),
                       "terms": tokens(f), "date": None, "lid": None, "check": _rule_check(h, b)})
    for entry in SOURCES.get("paragraphs", []):
        label = entry.get("label", "state")
        for h, b in _sections(entry["path"], entry.get("split", r"\n##\s+")):
            d = date_of(h)
            for para in re.split(r"\n\s*\n|\n(?=[-|*] )", b):
                para = para.strip()
                if len(para) < 50:
                    continue
                ch.append({"source": label, "heading": h, "text": para, "chars": len(para),
                           "terms": tokens(h + " " + para), "date": d, "lid": None, "check": ""})
    for L in _load_learned():
        f = L["title"] + "\n" + L["body"]
        terms = tokens(f) + [t for t in L.get("triggers", []) for _ in range(3)]
        ch.append({"source": "learned", "heading": L["title"], "text": L["body"][:240],
                   "chars": len(f), "terms": terms, "date": date_of(L.get("added", "")),
                   "lid": L["id"], "check": L.get("check", "")})
    for _sn, _sd in _index_skills():
        _f = _sn + ' ' + _sd
        ch.append({"source": "skill", "heading": _sn, "text": _sd, "chars": len(_f),
                   "terms": tokens(_f) * 2, "date": None, "lid": None,
                   "check": "Invoke the '" + _sn + "' skill for this."})
    _CH = ch
    global _EMB; _EMB = None
    df = Counter()
    for c in ch:
        for t in set(c["terms"]):
            df[t] += 1
    n = len(ch) or 1
    _AVGDL = sum(len(c["terms"]) for c in ch) / n
    _IDF = {t: math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) for t in df}
    _NEWEST = max([c["date"] for c in ch if c["date"]], default=None)
    _ALL = sum(c["chars"] for c in ch) // 4
    return {"chunks": len(ch), "corpus_tokens": _ALL,
            "learned_lessons": sum(1 for c in ch if c["source"] == "learned")}

def _recency(c):
    if not c["date"] or not _NEWEST:
        return 1.0
    return 1.0 + 0.6 * math.exp(-(_NEWEST - c["date"]).days / 45.0)

def _score(c, q, k1=1.5, b=0.75):
    tf = Counter(c["terms"]); dl = len(c["terms"]); s = 0.0
    for t in q:
        f = tf.get(t, 0)
        if f:
            contrib = _IDF.get(t, 0) * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / _AVGDL))
            if t in GENERIC:
                contrib *= GENERIC_W
            s += contrib
    return s * SRC_W.get(c["source"], 1.0) * _recency(c)

def _retrieve(task, k):
    q = set(tokens(task))
    bm = [_score(c, q) for c in _CH]
    maxbm = max(bm) if bm else 1.0
    maxbm = maxbm or 1.0
    sem = None
    emb = _ensure_emb()
    if emb is not None and emb is not False:
        try:
            qv = semantic.embed([task])[0]
            sem = emb @ qv
        except Exception:
            sem = None
    scored = []
    for i, c in enumerate(_CH):
        score = bm[i] / maxbm + (0.6 * float(sem[i]) * SRC_W.get(c["source"], 1.0) if sem is not None else 0.0)
        scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [(s, c) for s, c in scored[:k] if s > 0.04]

def _bump(lids):
    if not lids or not LEARNED.exists():
        return
    data = _load_learned()
    for L in data:
        if L["id"] in lids:
            L["retrievals"] = L.get("retrievals", 0) + 1
    _save_learned(data)

def recall(task, k=4, track=True):
    hits = _retrieve(task, k)
    rt = sum(c["chars"] for _, c in hits) // 4
    if track:
        _bump([c["lid"] for _, c in hits if c["source"] == "learned"])
    return {"task": task, "loaded_tokens": rt, "full_corpus_tokens": _ALL,
            "reduction_pct": 100 - (rt * 100 // max(_ALL, 1)),
            "lessons": [{"source": c["source"], "heading": c["heading"], "snippet": c["text"][:240],
                         "check": c.get("check", ""), "score": round(s, 2)} for s, c in hits]}

def preflight(task, k=4):
    """Pre-action checklist: scores ONLY the rules and learned lessons (the things with checks)."""
    q = set(tokens(task))
    cand = [c for c in _CH if c.get("check") and c["source"] in ("rule", "learned")]
    qn = q - GENERIC  # distinctive (non-generic) query terms
    def overlap(c):
        ct = set(c["terms"])
        return len(qn & ct)
    scored = sorted(((_score(c, q), c) for c in cand), key=lambda x: -x[0])
    # keep only matches that clear the score floor AND share >=2 distinctive concepts
    # (a single coincidental word like "delete" or "tool" is not enough to fire a checklist)
    top = [(sc, c) for sc, c in scored[:k] if sc > PREFLIGHT_FLOOR and overlap(c) >= PREFLIGHT_OVERLAP_MIN]
    _bump([c["lid"] for sc, c in top if c["source"] == "learned"])
    checks = [{"from": c["heading"][:60], "check": c["check"]} for sc, c in top]
    return {"task": task, "checklist": checks, "lessons_considered": len(cand)}

def _next_lid(data):
    """Collision-safe id even after prune() removes earlier lessons."""
    mx = 0
    for L in data:
        m = re.search(r"(\d+)$", str(L.get("id", "")))
        if m:
            mx = max(mx, int(m.group(1)))
    return "learned-" + str(mx + 1)

def learn(title, body, check="", triggers=None):
    data = _load_learned()
    if not triggers:
        seen, triggers = set(), []
        for t in tokens(title + " " + body):
            if t not in seen:
                seen.add(t); triggers.append(t)
        triggers = triggers[:14]
    # DEDUP: a recurring failure (or a re-phrased lesson) must not bloat memory with
    # near-identical entries. If an existing lesson shares >60% of triggers, bump its
    # seen_count and refresh its check/body instead of appending a duplicate.
    tnew = set(triggers)
    for L in data:
        told = set(L.get("triggers", []))
        if told and tnew:
            jac = len(tnew & told) / len(tnew | told)
            if jac > 0.6:
                L["seen_count"] = L.get("seen_count", 1) + 1
                if check:
                    L["check"] = check
                L["body"] = body or L.get("body", "")
                _save_learned(data)
                build()
                return {"deduped_into": L["id"], "seen_count": L["seen_count"],
                        "total_learned": len(data)}
    data.append({"id": _next_lid(data), "title": title, "body": body, "check": check,
                 "triggers": triggers, "added": TODAY, "retrievals": 0, "seen_count": 1})
    _save_learned(data)
    build()
    return {"learned": title, "total_learned": len(data)}

def audit():
    battery = ["edit a large source file", "send a batch of outbound messages",
        "write public website copy", "database uniqueness query", "asked to keep working late",
        "deploy a page with inline javascript", "a feature that was parked",
        "status of an outbound campaign", "current top priority", "configure a voice assistant",
        "scrape a website for data", "admin access control", "deploy via git",
        "regenerate sample data", "payment webhook handling", "avoid AI-sounding copy",
        "publish a repo and commit secrets"]
    used = set()
    for qq in battery:
        for _, c in _retrieve(qq, 5):
            used.add(id(c))
    cold = [c for c in _CH if id(c) not in used]
    cold_tok = sum(c["chars"] for c in cold) // 4
    stale = [c for c in _CH if c["source"] == "state" and c["date"] and _NEWEST
             and (_NEWEST - c["date"]).days > 30]
    return {"corpus_chunks": len(_CH), "corpus_tokens": _ALL,
            "cold_chunks": len(cold), "cold_tokens": cold_tok,
            "stale_state_chunks": len(stale), "stale_tokens": sum(c["chars"] for c in stale) // 4,
            "archivable_pct": cold_tok * 100 // max(_ALL, 1)}

def prune(min_age_days=14):
    """Retire learned lessons that are dead weight, safely.

    A lesson is retired ONLY if ALL hold: never retrieved, seen once (not recurring),
    AND older than min_age_days. This protects freshly-added lessons (which legitimately
    have 0 retrievals) and recurring-failure lessons from being nuked.
    """
    data = _load_learned()
    today = datetime.date.today()
    def is_dead(L):
        if L.get("retrievals", 0) > 0:
            return False                       # proven useful
        if L.get("seen_count", 1) > 1:
            return False                       # recurring failure, keep
        d = date_of(L.get("added", ""))
        if d and (today - d).days < min_age_days:
            return False                       # too fresh to judge
        return True
    dead = [L for L in data if is_dead(L)]
    keep = [L for L in data if not is_dead(L)]
    if dead:
        arch = json.loads(ARCHIVE.read_text(encoding="utf-8")) if ARCHIVE.exists() else []
        arch.extend(dead)
        ARCHIVE.write_text(json.dumps(arch, indent=2), encoding="utf-8")
        _save_learned(keep)
        build()
    return {"retired": [L["title"] for L in dead], "kept": [L["title"] for L in keep]}

def maintain(min_age_days=14):
    """One self-maintenance pass: report dead weight, retire safely, flag duplicates.
    Safe to run on a schedule or at session wrap."""
    a = audit()
    p = prune(min_age_days)
    d = consolidate()
    return {"audit": {k: a[k] for k in ("corpus_chunks", "cold_tokens", "archivable_pct")},
            "pruned": p["retired"], "kept": len(p["kept"]),
            "merge_candidates": d["near_duplicates"]}

def consolidate():
    """Flag near-duplicate learned lessons (trigger-set overlap) as merge candidates."""
    data = _load_learned()
    dups = []
    for i in range(len(data)):
        for j in range(i + 1, len(data)):
            a, b = set(data[i].get("triggers", [])), set(data[j].get("triggers", []))
            if a and b:
                jac = len(a & b) / len(a | b)
                if jac > 0.55:
                    dups.append({"a": data[i]["id"], "b": data[j]["id"], "overlap": round(jac, 2)})
    return {"near_duplicates": dups}

# --- index cache: preflight runs on every risky tool call, so avoid re-parsing the
# full corpus each time. Cache the built index keyed on source-file mtimes. A stale or
# truncated cache simply fails validation and triggers a clean rebuild (never wrong).
_CACHE = ROOT / "harness-memory" / ".index_cache.pkl"

def _fingerprint():
    parts = []
    rels = ["recall.sources.json", "harness-memory/rule_checks.json"]
    rels += [e["path"] for e in SOURCES.get("rules", [])]
    rels += [e["path"] for e in SOURCES.get("paragraphs", [])]
    for rel in rels:
        pp = ROOT / rel
        parts.append(rel + ":" + (str(pp.stat().st_mtime_ns) if pp.exists() else "0"))
    if LEARNED.exists():
        parts.append("learned:" + str(LEARNED.stat().st_mtime_ns))
    sk = ROOT / (SOURCES.get("skills_dir") or ".claude/skills")
    if SOURCES.get("skills_dir") and sk.exists():
        for d in sorted(sk.iterdir()):
            f = d / "SKILL.md"
            if f.exists():
                parts.append(d.name + ":" + str(f.stat().st_mtime_ns))
    return hashlib.md5("|".join(parts).encode()).hexdigest()

def _load_or_build():
    global _CH, _IDF, _AVGDL, _NEWEST, _ALL
    fp = _fingerprint()
    try:
        if _CACHE.exists():
            d = pickle.loads(_CACHE.read_bytes())
            if d.get("fp") == fp and d.get("CH"):
                _CH, _IDF, _AVGDL, _NEWEST, _ALL = d["CH"], d["IDF"], d["AVGDL"], d["NEWEST"], d["ALL"]
                return {"chunks": len(_CH), "cached": True}
    except Exception:
        pass
    r = build()
    try:
        _CACHE.write_bytes(pickle.dumps(
            {"fp": fp, "CH": _CH, "IDF": _IDF, "AVGDL": _AVGDL, "NEWEST": _NEWEST, "ALL": _ALL}))
    except Exception:
        pass
    r["cached"] = False
    return r

_load_or_build()
