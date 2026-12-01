"""Seconds per message for respond() with the real parts, one message at a time, with graphics memory.

    python evals/end_to_end/speed.py [--model qwen3.5:27b] [--repeats 5]

Uses four cases from cases.jsonl, picked before 2026-11-29 as two answers (one long reply, one short)
and two hand-overs (one the model chose after one search, one the code made after a second search
found nothing). The code no longer makes a hand-over when search finds nothing: the model replies in
its own words and may offer staff. The names in CASES say what each case was picked for. Graphics
memory is sampled with nvidia-smi every 0.2 s while each message runs; Ollama's own figure for the
loaded models is recorded before and after. Since 2026-11-24 the page check is part of what is timed,
so results from before that date are not comparable. Writes notes/evidence/assets/end-to-end-speed-*.json/.txt.
"""

import argparse
import json
import os
import statistics
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

from chat.answer import respond
from chat.conversation import Message
from chat.embedding import OllamaEmbedder
from chat.knowledge.store import PostgresStore
from chat.llm.ollama import OllamaModel
from chat.page_check import CheckedSearch
from chat.retrieval import Retriever
from chat.runtime import run

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[3] / "notes" / "evidence" / "assets"
CASES = {"cov-13": "answer (long reply)", "cov-05": "answer (short reply)",
         "staff-01": "hand-over chosen by the model", "near-06": "hand-over after a second empty search"}
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")


def gpu_used_mib() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, check=True)
    return int(out.stdout.split()[0])


class GpuSampler:
    def __enter__(self):
        self.samples, self._stop = [], threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def _loop(self):
        while not self._stop.is_set():
            self.samples.append(gpu_used_mib())
            self._stop.wait(0.2)

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join()


def loaded_models() -> list[dict]:
    return [{"name": m["name"], "size_vram_bytes": m.get("size_vram")} for m in httpx.get(f"{OLLAMA}/api/ps").json().get("models", [])]


async def measure(model_name: str, repeats: int) -> dict:
    cases = {c["id"]: c for c in (json.loads(l) for l in (HERE / "cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip())}
    model = OllamaModel(OLLAMA, model_name, timeout_seconds=180)
    embedder = OllamaEmbedder(OLLAMA)
    rows = []
    before = loaded_models()
    async with PostgresStore(os.environ["DATABASE_URL"], timeout_seconds=30) as store:
        retriever = CheckedSearch(Retriever(embedder, store), model)
        for case_id, what in CASES.items():
            conversation = [Message(m["role"], m["text"]) for m in cases[case_id]["conversation"]]
            for attempt in range(1, repeats + 1):
                with GpuSampler() as gpu:
                    started = time.perf_counter()
                    outcome = await respond(model, retriever, conversation)
                    seconds = time.perf_counter() - started
                rows.append({"case": case_id, "what": what, "attempt": attempt, "seconds": round(seconds, 3),
                             "searches": outcome.searches, "handover": outcome.handover is not None,
                             "sources": len(outcome.sources), "reply_chars": len(outcome.reply),
                             "gpu_mib_min": min(gpu.samples), "gpu_mib_max": max(gpu.samples)})
                print(rows[-1])
    await model.close()
    await embedder.close()
    return {"model": model_name, "loaded_before": before, "loaded_after": loaded_models(),
            "gpu_total_mib": int(subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                                                capture_output=True, text=True).stdout.split()[0]),
            "rows": rows}


def summarise(result: dict) -> str:
    lines = [f"Speed of respond() on {result['model']}, one message at a time, warm models", ""]
    for case_id, what in CASES.items():
        rows = [r for r in result["rows"] if r["case"] == case_id]
        s = [r["seconds"] for r in rows]
        lines.append(f"{case_id:<9} {what:<40} n={len(s)} median {statistics.median(s):.2f}s  min {min(s):.2f}s  max {max(s):.2f}s  "
                     f"searches {sorted({r['searches'] for r in rows})}  hand-over {sorted({r['handover'] for r in rows})}  "
                     f"reply chars {statistics.median(r['reply_chars'] for r in rows):.0f}")
    lines.append("")
    lines.append(f"Graphics memory used during messages: {min(r['gpu_mib_min'] for r in result['rows'])}-"
                 f"{max(r['gpu_mib_max'] for r in result['rows'])} MiB of {result['gpu_total_mib']} MiB")
    for m in result["loaded_after"]:
        lines.append(f"Ollama reports {m['name']} holding {m['size_vram_bytes'] / 2**20:.0f} MiB of graphics memory")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3.5:27b")
    parser.add_argument("--repeats", type=int, default=5)
    arguments = parser.parse_args()
    result = run(measure(arguments.model, arguments.repeats))
    stem = str(EVIDENCE / f"end-to-end-speed-{arguments.model.replace(':', '-')}-{datetime.now():%Y-%m-%d-%H%M%S}")
    Path(stem + ".json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    summary = summarise(result)
    Path(stem + ".txt").write_text(summary, encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
