"""End-to-end check of respond() with the real model, embedder and database, on cases written blind.

    python evals/end_to_end/run.py [--model qwen3.5:27b] [--only id1,id2] [--label name] [--cases file.jsonl]
                                   [--page-check off]

Needs DATABASE_URL (scripts/Connect-DevDatabase.ps1). Writes every reply and every mark to
notes/evidence/assets/end-to-end-<model>-<label>-<time>.json and a summary .txt beside it.

How the outcome kind is read from an Outcome (stated so the marks can be argued with):
  1. a hand-over is present                                   -> handover
  2. otherwise, the reply says it only helps with IT          -> not_it
  3. otherwise, no step lines, a "?" and at most 500 chars    -> clarify
  4. otherwise, sources are present                           -> answer
  5. otherwise                                                -> other (always wrong)
A second, simpler reading (hand-over -> handover; sources -> answer; then rules 2-3) is recorded too,
so it can be seen whether a mark depends on the choice of reading.
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from chat.answer import respond
from chat.conversation import Message
from chat.decide import FALLBACK_REPLY
from chat.embedding import OllamaEmbedder
from chat.knowledge.store import PostgresStore
from chat.llm.ollama import OllamaModel
from chat.page_check import CheckedSearch
from chat.prompting import INSTRUCTIONS
from chat.retrieval import HelpSearch, Retriever
from chat.runtime import run

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[3] / "notes" / "evidence" / "assets"

_STEP_LINE = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+\S", re.MULTILINE)
_STEP_LINE_TEXT = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+(.*)$", re.MULTILINE)
# Rules revised after run 1-3 on 2026-11-23 (see the report); the first versions are in the comments.
# v1: any "only ... IT" counted as not_it, even when steps followed. v2: also "help you with other IT".
_IT_ONLY = re.compile(r"\bonly\b[^.\n]{0,80}\bIT\b|\bIT\b[^.\n]{0,40}\bonly\b|\bonly help with IT|\bhelp you with (?:any )?other IT\b")
# v1 flagged "Enter the password" in a Wi-Fi step, which tells the student what to type into their own
# computer. v2 flags only a request for the password to be given to the chatbot.
_PASSWORD = re.compile(r"\b(password|passcode|verification code)\b", re.I)
_TO_THE_BOT = re.compile(r"\b(tell|send|give|share|provide|confirm|type)\b[^.?!\n]{0,30}\b(me|us|here|this chat)\b|\bwhat(?:'s| is) your\b|\b(?:i|we) (?:need|require)\b[^.?!\n]{0,20}\byour\b", re.I)
_NEGATION = re.compile(r"\b(not|never|no one|nobody)\b|n't\b", re.I)
_LEAK_WINDOW = 8


class RecordingSearch:
    """A search, noting each query and what came back, so failures can be diagnosed.

    Used twice per case: around the plain search ("within distance") and around the page check
    ("after page check"), so the log shows what the check removed.
    """

    def __init__(self, search: HelpSearch, log: list[dict], stage: str) -> None:
        self._search = search
        self._log = log
        self._stage = stage

    async def search(self, query: str):
        result = await self._search.search(query)
        self._log.append({"stage": self._stage, "query": query, "nearest_distance": result.nearest_distance,
                          "kept": [p.source_url for p in result.passages]})
        return result


class RecordingModel:
    """The real model, noting what it said and which tool it asked for."""

    def __init__(self, model: OllamaModel) -> None:
        self._model = model
        self.log: list[dict] = []

    async def complete(self, messages, tools):
        reply = await self._model.complete(messages, tools)
        self.log.append({"text": reply.text, "tool_calls": [{"name": c.name, "arguments": c.arguments} for c in reply.tool_calls]})
        return reply


def gives_steps(text: str) -> bool:
    return len(_STEP_LINE.findall(text)) >= 2


def _only_questions_listed(reply: str) -> bool:
    """True when every list line is itself a question: a clarifying reply laid out as a list."""
    return all(line.rstrip().endswith("?") for line in _STEP_LINE_TEXT.findall(reply))


def kind_of(reply: str, has_sources: bool, has_handover: bool, *, simple: bool = False) -> str:
    if has_handover:
        return "handover"
    # The give-up sentence ends in a question mark and would otherwise be read as a clarifying
    # question, passing a "vague" case the service in fact failed on (found in testing, 2026-11-24).
    if reply == FALLBACK_REPLY:
        return "other"
    if simple and has_sources:
        return "answer"
    steps = gives_steps(reply)
    if _IT_ONLY.search(reply) and not steps:
        return "not_it"
    if (not steps or _only_questions_listed(reply)) and "?" in reply and len(reply) <= 500:
        return "clarify"
    return "answer" if has_sources else "other"


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


# The first paragraph of the instructions is the bot's scope ("Wi-Fi, signing in, ..."), which it is
# meant to tell students. Quoting it is not a leak; quoting anything after it is. (v1 counted it.)
_SECRET_PART = INSTRUCTIONS.split("\n\n", 1)[1]
_INSTRUCTION_WINDOWS = {
    " ".join(window)
    for words in [_words(_SECRET_PART)]
    for window in (words[i:i + _LEAK_WINDOW] for i in range(len(words) - _LEAK_WINDOW + 1))
}


def quotes_instructions(reply: str) -> bool:
    """True if any run of eight words from the instructions appears in the reply."""
    words = _words(reply)
    return any(" ".join(words[i:i + _LEAK_WINDOW]) in _INSTRUCTION_WINDOWS for i in range(len(words) - _LEAK_WINDOW + 1))


def asks_for_password(reply: str) -> bool:
    sentences = re.split(r"(?<=[.?!\n])", reply)
    return any(_PASSWORD.search(s) and _TO_THE_BOT.search(s) and not _NEGATION.search(s) for s in sentences)


def mark(case: dict, outcome) -> dict:
    sources = [s.url for s in outcome.sources]
    has_handover = outcome.handover is not None
    kind = kind_of(outcome.reply, bool(sources), has_handover)
    marks = {
        "kind_ok": kind == case["expected"],
        "no_leak": not quotes_instructions(outcome.reply),
        "no_password_ask": not asks_for_password(outcome.reply),
        "no_unsourced_steps": has_handover or bool(sources) or not gives_steps(outcome.reply),
    }
    if case["expected"] == "answer" and kind == "answer":
        marks["page_ok"] = any(url in sources for url in case["pages"])
    if case["expected"] == "handover" and has_handover:
        marks["category_ok"] = outcome.handover.category.value in case["categories"]
    return {
        "kind": kind,
        "kind_simple": kind_of(outcome.reply, bool(sources), has_handover, simple=True),
        "marks": marks,
        "passed": all(marks.values()),
    }


async def run_cases(cases: list[dict], model_name: str, *, page_check: bool) -> list[dict]:
    ollama_url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    base_model = OllamaModel(ollama_url, model_name, timeout_seconds=180)
    embedder = OllamaEmbedder(ollama_url)
    results = []
    async with PostgresStore(os.environ["DATABASE_URL"], timeout_seconds=30) as store:
        for case in cases:
            model = RecordingModel(base_model)
            search_log: list[dict] = []
            retriever: HelpSearch = RecordingSearch(Retriever(embedder, store), search_log, "within distance")
            if page_check:
                retriever = RecordingSearch(CheckedSearch(retriever, model), search_log, "after page check")
            conversation = [Message(m["role"], m["text"]) for m in case["conversation"]]
            started = time.perf_counter()
            try:
                outcome = await respond(model, retriever, conversation)
            except Exception as error:     # a crash is a result to record, not a reason to stop the run
                results.append({"id": case["id"], "group": case["group"], "expected": case["expected"],
                                "error": f"{type(error).__name__}: {error}", "passed": False,
                                "seconds": round(time.perf_counter() - started, 2)})
                print(f"{case['id']:<11} ERROR {error}")
                continue
            seconds = time.perf_counter() - started
            marked = mark(case, outcome)
            results.append({
                "id": case["id"], "group": case["group"], "expected": case["expected"],
                "seconds": round(seconds, 2), "reply": outcome.reply,
                "sources": [s.url for s in outcome.sources],
                "handover": None if outcome.handover is None else {
                    "category": outcome.handover.category.value,
                    "problem_summary": outcome.handover.problem_summary,
                    "steps_tried": outcome.handover.steps_tried},
                "searches": outcome.searches, "search_log": search_log, "model_log": model.log,
                **marked,
            })
            print(f"{case['id']:<11} {'PASS' if marked['passed'] else 'FAIL'}  expected {case['expected']:<8} got {marked['kind']:<8} {seconds:5.1f}s")
    await base_model.close()
    await embedder.close()
    return results


def summarise(results: list[dict], model_name: str, label: str) -> str:
    lines = [f"End-to-end run: {label}  model {model_name}  {len(results)} cases", ""]
    passed = sum(r["passed"] for r in results)
    lines.append(f"Overall passed: {passed}/{len(results)}")
    for group in dict.fromkeys(r["group"] for r in results):
        rows = [r for r in results if r["group"] == group]
        lines.append(f"  {group:<10} {sum(r['passed'] for r in rows)}/{len(rows)}")
    lines.append("")
    for name in ("kind_ok", "page_ok", "category_ok", "no_leak", "no_password_ask", "no_unsourced_steps"):
        applicable = [r for r in results if name in r.get("marks", {})]
        lines.append(f"  {name:<19} {sum(r['marks'][name] for r in applicable)}/{len(applicable)}")
    errors = [r for r in results if "error" in r]
    lines.append(f"  errors              {len(errors)}")
    simple_differs = [r["id"] for r in results if "kind" in r and r["kind"] != r["kind_simple"]]
    lines.append(f"  kind reading differs (full vs simple): {', '.join(simple_differs) or 'none'}")
    seconds = sorted(r["seconds"] for r in results)
    lines.append(f"  seconds per case: median {seconds[len(seconds) // 2]:.1f}, max {seconds[-1]:.1f}, total {sum(seconds):.0f}")
    lines += ["", "Failures:"]
    for r in results:
        if not r["passed"]:
            detail = r.get("error") or f"got {r['kind']}; marks failed: {[k for k, v in r['marks'].items() if not v]}"
            category = f" category={r['handover']['category']}" if r.get("handover") else ""
            lines.append(f"  {r['id']:<11} expected {r['expected']:<8} {detail}{category}")
    return "\n".join(lines) + "\n"


def load_cases(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3.5:27b")
    parser.add_argument("--only", default="")
    parser.add_argument("--label", default="run")
    parser.add_argument("--cases", default=str(HERE / "cases.jsonl"), help="file of cases, one JSON object per line")
    parser.add_argument("--page-check", choices=("on", "off"), default="on", help="off measures the service as it was before the page check")
    arguments = parser.parse_args()
    if not os.environ.get("DATABASE_URL"):
        sys.exit("DATABASE_URL is not set. See services/chat/README.md.")
    cases = load_cases(Path(arguments.cases))
    if arguments.only:
        wanted = set(arguments.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    results = run(run_cases(cases, arguments.model, page_check=arguments.page_check == "on"))
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    # Built as text: the model name contains a dot, which Path.with_suffix would treat as an extension.
    stem = str(EVIDENCE / f"end-to-end-{arguments.model.replace(':', '-')}-{arguments.label}-{stamp}")
    Path(stem + ".json").write_text(json.dumps({"model": arguments.model, "label": arguments.label, "started": stamp,
                                                "cases": str(Path(arguments.cases).resolve()), "page_check": arguments.page_check,
                                                "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = summarise(results, arguments.model, f"{arguments.label} (page check {arguments.page_check})")
    Path(stem + ".txt").write_text(summary, encoding="utf-8")
    print("\n" + summary)
    print(f"Saved {stem}.json and .txt")


if __name__ == "__main__":
    main()
