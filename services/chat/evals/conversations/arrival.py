"""Times how soon a student sees the first words of a reply, against when the reply is finished.

    python evals/conversations/arrival.py --script evals/conversations/measure-1.json --label run1

Sends the first turn of each conversation in the script to the live chat service as a stream (the way
the chat page asks) and notes, for each: when the first words arrived, when the last words arrived,
when the finished reply arrived, how many pieces the words came in, and whether any were taken back.

Every question is written to a JSON Lines file under notes/evidence/assets as it finishes, and a
summary is printed and saved beside it. One request at a time, because the model runs on a shared PC.
"""

import argparse
import json
import statistics
import time
from datetime import datetime
from pathlib import Path

import httpx

ASSETS = Path(__file__).resolve().parents[4] / "notes" / "evidence" / "assets"


def ask(client: httpx.Client, question: str) -> dict:
    """One question, streamed. Times are seconds from sending."""
    body = {"messages": [{"role": "student", "text": question}]}
    seen = {"status": 0, "first_words": None, "last_words": None, "finished": None, "pieces": 0, "retracts": 0, "stages": [], "ended_with": None}
    started = time.perf_counter()
    try:
        with client.stream("POST", "/api/chat", json=body, headers={"Accept": "text/event-stream"}) as response:
            seen["status"] = response.status_code
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                event, at = json.loads(line.removeprefix("data: ")), round(time.perf_counter() - started, 2)
                if event["event"] == "text":
                    seen["pieces"] += 1
                    seen["last_words"] = at
                    if seen["first_words"] is None:
                        seen["first_words"] = at
                elif event["event"] == "retract":
                    seen["retracts"] += 1
                elif event["event"] == "stage":
                    seen["stages"].append(event["stage"])
                else:
                    seen["finished"], seen["ended_with"] = at, event["event"]
                    seen["basis"], seen["handover"] = event.get("basis"), event.get("handover") is not None
    except httpx.HTTPError as error:
        seen["ended_with"] = f"{type(error).__name__}: {error}"
    return seen


def summary(rows: list[dict]) -> dict:
    replied = [row for row in rows if row["ended_with"] == "reply"]
    shown_early = [row for row in replied if row["first_words"] is not None]

    def spread(values: list[float]) -> dict:
        return {"median": round(statistics.median(values), 2), "slowest": max(values), "fastest": min(values)} if values else {}

    return {
        "questions": len(rows),
        "ended_with_a_reply": len(replied),
        "words_shown_before_the_reply_finished": len(shown_early),
        "replies_with_words_taken_back": sum(1 for row in replied if row["retracts"]),
        "seconds_to_first_words": spread([row["first_words"] for row in shown_early]),
        "seconds_to_finished_reply": spread([row["finished"] for row in replied]),
        "seconds_first_words_came_before_the_finished_reply": spread([round(row["finished"] - row["first_words"], 2) for row in shown_early]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--script", required=True, type=Path)
    parser.add_argument("--label", required=True)
    parser.add_argument("--site", default="https://chat.eam.test")
    parser.add_argument("--ca", type=Path, help="the cluster's CA certificate; without it the certificate is not checked")
    arguments = parser.parse_args()

    conversations = json.loads(arguments.script.read_text(encoding="utf-8"))
    questions = [(item["id"], item["turns"][0]) for item in conversations if item.get("turns")]
    stamp = datetime.now().strftime("%Y-%m-%d")
    results = ASSETS / f"{stamp}-arrival-{arguments.label}.jsonl"
    rows = []
    with httpx.Client(base_url=arguments.site, verify=str(arguments.ca) if arguments.ca else False, timeout=120) as client, results.open("w", encoding="utf-8") as out:
        for identity, question in questions:
            row = {"id": identity, "question": question, **ask(client, question)}
            rows.append(row)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            print(f"{identity:28} first words {row['first_words']}  finished {row['finished']}  {row['ended_with']}")
    report = summary(rows)
    results.with_suffix(".summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
