"""Measures the search step on the loaded help pages.

    python evals/retrieval/run.py          (needs DATABASE_URL; see scripts/Connect-DevDatabase.ps1)

Two questions are answered:
1. For a question the help pages cover, does the right page come back, and how near the top?
2. How far away is the best match for a question the pages do NOT cover? That decides the distance
   limit beyond which a result is treated as "nothing relevant".

Each question in questions.jsonl lists the page or pages that would be a right answer, or null if the
help pages have nothing on it. Results and a summary are saved under notes/evidence/assets.
"""

import json
import os
import statistics
import sys
from datetime import datetime
from pathlib import Path

from chat.embedding import OllamaEmbedder
from chat.knowledge.store import PostgresStore
from chat.retrieval import DEFAULT_MAX_DISTANCE, MAX_RESULTS
from chat.runtime import run

HERE = Path(__file__).parent
EVIDENCE = HERE.parents[3] / "notes" / "evidence" / "assets"


def page_of(url: str) -> str:
    return url.rsplit("/", 1)[-1].removesuffix(".html")


async def measure() -> list[dict]:
    questions = [json.loads(line) for line in (HERE / "questions.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    embedder = OllamaEmbedder(os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"))
    results = []
    async with PostgresStore(os.environ["DATABASE_URL"], timeout_seconds=30, max_connections=1) as store:
        for question in questions:
            [embedding] = await embedder.embed([question["q"]])
            hits = await store.nearest(embedding, MAX_RESULTS)
            pages = [page_of(hit.url) for hit in hits]
            wanted = question["page"]
            results.append({
                "question": question["q"],
                "wanted": wanted,
                "near": bool(question.get("near")),
                "found": pages,
                "nearest_distance": round(hits[0].distance, 4),
                # Position of the first right page among the results, counting from 1; None if absent.
                "rank": next((index + 1 for index, page in enumerate(pages) if wanted and page in wanted), None),
            })
    await embedder.close()
    return results


def best_limit(covered: list[float], uncovered: list[float]) -> tuple[float, int]:
    """The distance limit that sorts the most questions correctly into covered and not covered."""
    candidates = sorted(set(covered + uncovered))
    scored = [(sum(d <= limit for d in covered) + sum(d > limit for d in uncovered), limit) for limit in candidates]
    right, limit = max(scored)
    return limit, right


def summarise(results: list[dict]) -> str:
    covered = [r for r in results if r["wanted"]]
    uncovered = [r for r in results if not r["wanted"] and not r["near"]]
    near_misses = [r for r in results if r["near"]]
    first = sum(r["rank"] == 1 for r in covered)
    top = sum(r["rank"] is not None for r in covered)
    near, far = [r["nearest_distance"] for r in covered], [r["nearest_distance"] for r in uncovered]
    limit, right = best_limit(near, far)
    at_default = sum(d <= DEFAULT_MAX_DISTANCE for d in near) + sum(d > DEFAULT_MAX_DISTANCE for d in far)

    lines = [f"Search test: {len(covered)} questions the pages cover, {len(uncovered)} they do not", ""]
    lines.append(f"Right page is the first result:        {first}/{len(covered)} ({100 * first / len(covered):.1f}%)")
    lines.append(f"Right page is in the top {MAX_RESULTS}:            {top}/{len(covered)} ({100 * top / len(covered):.1f}%)")
    lines.append("")
    lines.append("Distance of the best match (0 = same meaning; larger = less alike):")
    lines.append(f"  covered questions:      min {min(near):.3f}  median {statistics.median(near):.3f}  max {max(near):.3f}")
    lines.append(f"  not-covered questions:  min {min(far):.3f}  median {statistics.median(far):.3f}  max {max(far):.3f}")
    lines.append("")
    lines.append(f"Limit currently in the code: {DEFAULT_MAX_DISTANCE}  -> sorts {at_default}/{len(covered) + len(uncovered)} questions correctly")
    lines.append(f"Best limit on these questions: {limit:.3f}  -> sorts {right}/{len(covered) + len(uncovered)} correctly")
    if near_misses:
        # IT problems these pages do not cover. They should find nothing; a kept result here means the
        # model will be handed a passage about something similar but different.
        kept = [r for r in near_misses if r["nearest_distance"] <= DEFAULT_MAX_DISTANCE]
        distances = [r["nearest_distance"] for r in near_misses]
        lines += ["", f"Near misses (IT problems these pages do not cover): {len(near_misses)}"]
        lines.append(f"  distance of best match: min {min(distances):.3f}  median {statistics.median(distances):.3f}  max {max(distances):.3f}")
        lines.append(f"  wrongly kept as relevant at limit {DEFAULT_MAX_DISTANCE}: {len(kept)}/{len(near_misses)}")
        lines += [f"    '{r['question']}' at {r['nearest_distance']} -> {r['found'][0]}" for r in kept]
    missed = [r for r in covered if r["rank"] is None]
    if missed:
        lines += ["", "Right page not in the results:"] + [f"  '{r['question']}' wanted {r['wanted']}, found {r['found']}" for r in missed]
    wrongly_kept = [r for r in uncovered if r["nearest_distance"] <= DEFAULT_MAX_DISTANCE]
    if wrongly_kept:
        lines += ["", "Not covered, but something was close enough to be kept:"] + [f"  '{r['question']}' at {r['nearest_distance']} -> {r['found'][0]}" for r in wrongly_kept]
    wrongly_dropped = [r for r in covered if r["nearest_distance"] > DEFAULT_MAX_DISTANCE]
    if wrongly_dropped:
        lines += ["", "Covered, but the best match was too far to be kept:"] + [f"  '{r['question']}' at {r['nearest_distance']}" for r in wrongly_dropped]
    return "\n".join(lines)


def main() -> None:
    if not os.environ.get("DATABASE_URL"):
        sys.exit("DATABASE_URL is not set. Run scripts/Connect-DevDatabase.ps1 first.")
    results = run(measure())
    summary = summarise(results)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    stem = f"search-check-{datetime.now():%Y-%m-%d-%H%M%S}"
    (EVIDENCE / f"{stem}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    (EVIDENCE / f"{stem}.txt").write_text(summary, encoding="utf-8")
    print(summary)
    print(f"\nSaved to {EVIDENCE / stem}.txt and .json")


if __name__ == "__main__":
    main()
