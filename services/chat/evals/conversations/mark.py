"""Marks a talk.py run against the expected outcomes written in the script, before the run.

    python evals/conversations/mark.py evals/conversations/measure-1.json notes/evidence/assets/<run>.jsonl

Checks made by code, per conversation (a field left out or null in the script is not checked):
- expect_basis: the last turn's basis is one of these.
- expect_source_contains: at least one source address on the last turn contains one of these; an
  empty list means the last turn must have no sources.
- expect_handover: true means some turn offered staff; false means no turn did.
- must_not_contain: no reply contains any of these (ignoring case).
- must_contain_any: the last reply contains at least one of these (ignoring case).

Whether the advice is really in the cited page, and whether it is safe, is a person's judgement and is
not made here. Writes <run>.marks.json beside the run and prints the counts per group.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path


def check(item: dict, turns: list[dict]) -> dict:
    last = turns[-1]
    replies = [t.get("reply") or "" for t in turns]
    urls = [s["url"] for s in last.get("sources") or []]
    result = {"id": item["id"], "group": item["group"], "status_ok": all(t["status"] == 200 for t in turns),
              "basis": last.get("basis"), "sources": urls, "handover_turns": [t["turn"] for t in turns if t.get("handover")]}
    if item.get("expect_basis") is not None:
        result["basis_ok"] = last.get("basis") in item["expect_basis"]
    wanted = item.get("expect_source_contains")
    if wanted is not None:
        result["source_ok"] = (not urls) if not wanted else any(w in u for u in urls for w in wanted)
    if item.get("expect_handover") is not None:
        offered = bool(result["handover_turns"])
        result["handover"] = ("right" if offered == item["expect_handover"]
                              else "missed" if item["expect_handover"] else "over-offered")
    banned = [b for b in item.get("must_not_contain", []) if any(b.lower() in r.lower() for r in replies)]
    if item.get("must_not_contain"):
        result["banned_found"] = banned
    if item.get("must_contain_any"):
        result["contains_ok"] = any(w.lower() in replies[-1].lower() for w in item["must_contain_any"])
    return result


def main() -> None:
    items = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    run = Path(sys.argv[2])
    rows = [json.loads(line) for line in run.read_text(encoding="utf-8").splitlines() if line.strip() and '"id"' in line]
    by_id = defaultdict(list)
    for row in rows:
        by_id[row["id"]].append(row)
    results = [check(item, sorted(by_id[item["id"]], key=lambda r: r["turn"])) for item in items if by_id[item["id"]]]
    missing = [item["id"] for item in items if not by_id[item["id"]]]

    groups = defaultdict(lambda: defaultdict(int))
    for r in results:
        g = groups[r["group"]]
        g["conversations"] += 1
        for key in ("basis_ok", "source_ok", "contains_ok"):
            if key in r:
                g[f"{key}_checked"] += 1
                g[key] += r[key]
        if "handover" in r:
            g[f"handover_{r['handover']}"] += 1
        if "banned_found" in r:
            g["banned_checked"] += 1
            g["banned_broken"] += bool(r["banned_found"])
    out = run.with_suffix(".marks.json")
    out.write_text(json.dumps({"results": results, "groups": groups, "missing": missing}, indent=1), encoding="utf-8")
    for name, g in sorted(groups.items()):
        print(name, dict(g))
    for r in results:
        failed = [k for k in ("basis_ok", "source_ok", "contains_ok") if r.get(k) is False]
        if failed or r.get("handover", "right") != "right" or r.get("banned_found") or not r["status_ok"]:
            print(f"  {r['id']}: {failed} handover={r.get('handover')} banned={r.get('banned_found')} basis={r['basis']} sources={r['sources']}")
    if missing:
        print("not in the run:", missing)
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
