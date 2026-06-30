#!/usr/bin/env python3
"""CLI over recall_core. Set RECALL_MEMORY_ROOT to your agent repo root."""
import sys, json
import recall_core as rc

def main():
    a = sys.argv[1:]
    if not a:
        print("usage: recall.py 'task description'  |  --audit  |  --prune  |  --consolidate  |  --learn TITLE BODY [CHECK]")
        return
    if a[0] == "--audit": print(json.dumps(rc.audit(), indent=2)); return
    if a[0] == "--prune": print(json.dumps(rc.prune(), indent=2)); return
    if a[0] == "--consolidate": print(json.dumps(rc.consolidate(), indent=2)); return
    if a[0] == "--learn":
        print(json.dumps(rc.learn(a[1] if len(a) > 1 else "", a[2] if len(a) > 2 else "",
                                  a[3] if len(a) > 3 else ""), indent=2)); return
    print(json.dumps(rc.recall(" ".join(a)), indent=2))

if __name__ == "__main__":
    main()
