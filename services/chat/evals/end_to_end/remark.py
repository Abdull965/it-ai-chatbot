"""Mark a saved end-to-end run again with the current rules in run.py, without asking the model again.

    python evals/end_to_end/remark.py <run.json> [...]

Used when a marking rule is found to be wrong after a run. The original summary is kept; this writes
<run>-remarked.json and .txt beside it, so the scores before and after the change can both be shown.
Needs no database or model: every reply, source and hand-over is in the saved file.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import HERE, load_cases, mark, summarise  # noqa: E402


def _as_outcome(result: dict) -> SimpleNamespace:
    handover = None
    if result["handover"]:
        handover = SimpleNamespace(category=SimpleNamespace(value=result["handover"]["category"]), **{
            k: v for k, v in result["handover"].items() if k != "category"})
    return SimpleNamespace(reply=result["reply"], sources=[SimpleNamespace(url=u) for u in result["sources"]], handover=handover)


def remark(path: Path) -> None:
    saved = json.loads(path.read_text(encoding="utf-8"))
    # Runs saved before run.py recorded its cases file all used cases.jsonl.
    cases = {c["id"]: c for c in load_cases(Path(saved.get("cases", HERE / "cases.jsonl")))}
    for result in saved["results"]:
        if "error" not in result:
            result.update(mark(cases[result["id"]], _as_outcome(result)))
    stem = str(path)[: -len(".json")] + "-remarked"
    Path(stem + ".json").write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = summarise(saved["results"], saved["model"], saved["label"] + " (re-marked)")
    Path(stem + ".txt").write_text(summary, encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        remark(Path(argument))
