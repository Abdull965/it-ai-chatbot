"""Several students at once: sends questions to a running chat service over HTTPS and times each one.

    python evals/end_to_end/load_http.py --students 4 --seconds 60 --label four

Each "student" asks a question, waits for the reply, pauses, and asks the next, until the time is up.
Every request is written to a CSV under notes/evidence/assets (time sent, status, seconds), and a
summary is printed. It talks to the copies in the cluster the same way run_http.py does.

A reply of 503 "busy" is the service protecting itself and is counted separately from a failure.
"""

import argparse
import asyncio
import csv
import ssl
import time
from datetime import datetime
from pathlib import Path

import httpx

from run import EVIDENCE

# Ordinary IT questions, so that each one makes the model write an answer. They were chosen when the
# first set of help pages (since replaced) covered them all.
QUESTIONS = [
    "my wifi keeps dropping out",
    "how do I connect to a wireless network",
    "my printer is not printing, the job just sits there",
    "how do I change my password",
    "the screen keeps locking too quickly",
    "how do I share a folder with someone",
    "bluetooth will not find my headphones",
    "how do I change the keyboard layout",
]


def refusal_code(response: httpx.Response) -> str:
    """The service's own refusals are JSON with a code. The entry point's are plain text ("Bad Gateway")
    when the copy it chose has just died, and reading those as JSON once ended a whole run."""
    try:
        return str(response.json().get("code", "refused"))
    except ValueError:
        return "entry-point"


async def student(number: int, client: httpx.AsyncClient, site: str, until: float, pause: float, rows: list[dict]) -> None:
    turn = number      # each student starts at a different question
    while time.monotonic() < until:
        question = QUESTIONS[turn % len(QUESTIONS)]
        turn += 1
        sent = datetime.now()
        started = time.perf_counter()
        try:
            response = await client.post("/api/chat", json={"messages": [{"role": "student", "text": question}]},
                                         extensions={"sni_hostname": site})
            status = str(response.status_code)
            outcome = "answered" if response.status_code == 200 else refusal_code(response)
        except httpx.HTTPError as error:
            status, outcome = "none", type(error).__name__
        rows.append({"sent": sent.strftime("%H:%M:%S.%f")[:-3], "student": number, "status": status,
                     "outcome": outcome, "seconds": round(time.perf_counter() - started, 2)})
        await asyncio.sleep(pause)


async def run_load(students: int, seconds: float, pause: float, address: str, site: str, ca_file: Path) -> list[dict]:
    rows: list[dict] = []
    async with httpx.AsyncClient(base_url=f"https://{address}", verify=ssl.create_default_context(cafile=str(ca_file)),
                                 headers={"Host": site}, timeout=httpx.Timeout(120, connect=5)) as client:
        until = time.monotonic() + seconds
        await asyncio.gather(*(student(n, client, site, until, pause, rows) for n in range(students)))
    return sorted(rows, key=lambda row: row["sent"])


def summarise(rows: list[dict], students: int, seconds: float) -> str:
    answered = sorted(row["seconds"] for row in rows if row["outcome"] == "answered")
    busy = sum(row["outcome"] == "busy" for row in rows)
    failed = len(rows) - len(answered) - busy
    lines = [f"{students} student(s) for {seconds:.0f} s: {len(rows)} requests, {len(answered)} answered, {busy} told 'busy', {failed} failed"]
    if answered:
        nine_in_ten = answered[min(len(answered) - 1, int(len(answered) * 0.9))]
        lines.append(f"  seconds to answer: median {answered[len(answered) // 2]:.1f}, nine in ten within {nine_in_ten:.1f}, slowest {answered[-1]:.1f}")
        lines.append(f"  answers per minute: {len(answered) / seconds * 60:.1f}")
    for outcome in sorted({row["outcome"] for row in rows} - {"answered", "busy"}):
        lines.append(f"  failed as {outcome}: {sum(row['outcome'] == outcome for row in rows)}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--students", type=int, default=1)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--pause", type=float, default=1.0, help="seconds a student waits after a reply before asking again")
    parser.add_argument("--label", default="load")
    parser.add_argument("--address", default="10.50.0.200")
    parser.add_argument("--site", default="chat.eam.test")
    parser.add_argument("--ca", default=str(Path.home() / ".eam" / "eam-ca.crt"))
    arguments = parser.parse_args()

    rows = asyncio.run(run_load(arguments.students, arguments.seconds, arguments.pause, arguments.address, arguments.site, Path(arguments.ca)))
    stem = EVIDENCE / f"chat-load-{arguments.label}-{datetime.now():%Y-%m-%d-%H%M%S}"
    with open(f"{stem}.csv", "w", newline="", encoding="ascii") as file:
        writer = csv.DictWriter(file, fieldnames=["sent", "student", "status", "outcome", "seconds"])
        writer.writeheader()
        writer.writerows(rows)
    summary = summarise(rows, arguments.students, arguments.seconds)
    Path(f"{stem}.txt").write_text(summary + "\n", encoding="utf-8")
    print(summary)
    print(f"Saved {stem}.csv and .txt")


if __name__ == "__main__":
    main()
