"""Measures the search step on the current library, using the questions of a conversation script.

    python evals/retrieval/measure_library.py evals/conversations/measure-1.json   (needs DATABASE_URL and OLLAMA_URL)

Questions whose script entry names expected pages (expect_source_contains non-empty) count as
covered; group b-not-covered counts as not covered. For each, the first student turn is searched
exactly as the service searches it, and the nearest 50 passages are kept: the five the service would
see, the distance of the best match, and where the first passage of a right page comes.

For a distance limit it then counts, over a range of limits: covered questions whose right page is
kept in the top five, and not-covered questions with nothing kept. Results are saved under
notes/evidence/assets as 2026-11-29-testing-measure-search.{json,txt}.
"""

import json
import os
import sys
from pathlib import Path

from chat.embedding import OllamaEmbedder
from chat.knowledge.store import PostgresStore
from chat.retrieval import DEFAULT_MAX_DISTANCE, MAX_RESULTS
from chat.runtime import run

EVIDENCE = Path(__file__).resolve().parents[4] / "notes" / "evidence" / "assets"


async def measure(items: list[dict]) -> list[dict]:
    embedder = OllamaEmbedder(os.environ["OLLAMA_URL"])
    results = []
    async with PostgresStore(os.environ["DATABASE_URL"], timeout_seconds=30, max_connections=1) as store:
        for item in items:
            question = item["turns"][0]
            [embedding] = await embedder.embed([question])
            hits = await store.nearest(embedding, 50)
            wanted = item.get("expect_source_contains") or []
            right = next(((i + 1, h.distance) for i, h in enumerate(hits) if any(w in h.url for w in wanted)), (None, None))
            results.append({
                "id": item["id"], "group": item["group"], "question": question, "covered": bool(wanted), "wanted": wanted,
                "top5": [{"url": h.url.rsplit("/", 1)[-1], "distance": round(h.distance, 4)} for h in hits[:MAX_RESULTS]],
                "nearest_distance": round(hits[0].distance, 4),
                "right_rank": right[0], "right_distance": None if right[1] is None else round(right[1], 4),
            })
    await embedder.close()
    return results


def sorted_at(results: list[dict], limit: float) -> dict:
    covered = [r for r in results if r["covered"]]
    uncovered = [r for r in results if r["group"] == "b-not-covered"]
    kept_right = sum(r["right_rank"] is not None and r["right_rank"] <= MAX_RESULTS and r["right_distance"] <= limit for r in covered)
    nothing_for_uncovered = sum(r["nearest_distance"] > limit for r in uncovered)
    wrong_kept_for_covered = sum(sum(t["distance"] <= limit and not any(w in t["url"] for w in r["wanted"]) for t in r["top5"]) for r in covered)
    return {"limit": limit, "covered": len(covered), "right_page_kept": kept_right, "uncovered": len(uncovered),
            "uncovered_nothing_kept": nothing_for_uncovered, "wrong_page_passages_kept_for_covered": wrong_kept_for_covered}


def main() -> None:
    if not os.environ.get("DATABASE_URL") or not os.environ.get("OLLAMA_URL"):
        sys.exit("Set DATABASE_URL (scripts/Connect-DevDatabase.ps1) and OLLAMA_URL first.")
    items = [i for i in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
             if "turns" in i and (i.get("expect_source_contains") or i["group"] == "b-not-covered")]
    results = run(measure(items))
    limits = [round(0.30 + 0.01 * n, 2) for n in range(26)]
    table = [sorted_at(results, limit) for limit in limits]
    lines = [f"current limit {DEFAULT_MAX_DISTANCE}: {sorted_at(results, DEFAULT_MAX_DISTANCE)}", ""]
    lines += [f"{r['id']:<22} nearest {r['nearest_distance']:.3f} {r['top5'][0]['url'][:45]:<45} right rank {r['right_rank']} at {r['right_distance']}"
              for r in results]
    lines += [""] + [json.dumps(row) for row in table]
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "2026-11-29-testing-measure-search.json").write_text(json.dumps({"results": results, "limits": table}, indent=1), encoding="utf-8")
    (EVIDENCE / "2026-11-29-testing-measure-search.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
