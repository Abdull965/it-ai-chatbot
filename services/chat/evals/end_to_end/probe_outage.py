"""Measures how long the chat service stops answering during a failure, to within a few seconds.

    python evals/end_to_end/probe_outage.py --seconds 900 --label pve-2-cut

load_http.py is the wrong tool for this: each of its students waits for a reply before asking again,
so one hung request hides up to two minutes. Here every probe is its own task, started on a fixed
clock whatever happened to the last one, with a short timeout:

  chat    POST /api/chat every --chat-every s (default 4), timeout 20 s. Needs the database (search)
          and the model.
  readyz  GET /readyz every 2 s, timeout 5 s. Needs the database only; writes nothing.
  healthz GET /healthz every 2 s, timeout 5 s. Needs only the process.

Each probe is appended to a CSV under notes/evidence/assets as it finishes (wall-clock time sent, kind,
status, outcome, seconds, and for an answer how many sources it cited), so a run that is cut short
keeps what it measured. Stops after --seconds, or early when --stop-file appears.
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

QUESTION = {"messages": [{"role": "student", "text": "my wifi keeps dropping out"}]}
FIELDS = ["sent", "kind", "status", "outcome", "seconds", "sources"]


def outcome_of(response: httpx.Response) -> tuple[str, str]:
    """('answered' or the refusal code, number of sources). The entry point's own refusals are plain text."""
    try:
        body = response.json()
    except ValueError:
        return "entry-point", ""
    if response.status_code == 200:
        return ("answered", str(len(body.get("sources", [])))) if "reply" in body else ("ok", "")
    return str(body.get("code", "refused")), ""


async def probe(kind: str, client: httpx.AsyncClient, site: str, timeout: float, writer, file) -> None:
    sent = datetime.now()
    started = time.perf_counter()
    try:
        if kind == "chat":
            response = await client.post("/api/chat", json=QUESTION, timeout=timeout, extensions={"sni_hostname": site})
        else:
            response = await client.get(f"/{kind}", timeout=timeout, extensions={"sni_hostname": site})
        status = str(response.status_code)
        outcome, sources = outcome_of(response)
    except httpx.HTTPError as error:
        status, outcome, sources = "none", type(error).__name__, ""
    writer.writerow({"sent": sent.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3], "kind": kind, "status": status,
                     "outcome": outcome, "seconds": round(time.perf_counter() - started, 2), "sources": sources})
    file.flush()


async def every(interval: float, kind: str, timeout: float, until: float, stop: Path, start, tasks: set) -> None:
    next_at = time.monotonic()
    while time.monotonic() < until and not stop.exists():
        task = asyncio.ensure_future(start(kind, timeout))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        next_at += interval
        await asyncio.sleep(max(0.0, next_at - time.monotonic()))


async def run(arguments, path: Path) -> None:
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=50)
    tls = ssl.create_default_context(cafile=arguments.ca)
    with open(path, "w", newline="", encoding="ascii") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        async with httpx.AsyncClient(base_url=f"https://{arguments.address}", verify=tls, headers={"Host": arguments.site},
                                     limits=limits, timeout=httpx.Timeout(20, connect=5)) as client:
            tasks: set = set()
            until = time.monotonic() + arguments.seconds
            stop = Path(arguments.stop_file) if arguments.stop_file else Path("::no-stop-file::")

            def start(kind: str, timeout: float):
                return probe(kind, client, arguments.site, timeout, writer, file)

            await asyncio.gather(every(arguments.chat_every, "chat", 20, until, stop, start, tasks),
                                 every(2, "readyz", 5, until, stop, start, tasks),
                                 every(2, "healthz", 5, until, stop, start, tasks))
            if tasks:
                await asyncio.wait(tasks)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=900)
    parser.add_argument("--chat-every", type=float, default=4.0)
    parser.add_argument("--label", default="outage")
    parser.add_argument("--stop-file", default="")
    parser.add_argument("--address", default="10.50.0.200")
    parser.add_argument("--site", default="chat.eam.test")
    parser.add_argument("--ca", default=str(Path.home() / ".eam" / "eam-ca.crt"))
    parser.add_argument("--out", default="", help="CSV path; default notes/evidence/assets/probe-<label>-<time>.csv")
    arguments = parser.parse_args()
    path = Path(arguments.out) if arguments.out else EVIDENCE / f"probe-{arguments.label}-{datetime.now():%Y-%m-%d-%H%M%S}.csv"
    asyncio.run(run(arguments, path))
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
