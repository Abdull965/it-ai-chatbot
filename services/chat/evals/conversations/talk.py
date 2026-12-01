"""Holds scripted multi-turn conversations with the live chat service and saves every turn exactly.

    python evals/conversations/talk.py --script evals/conversations/script.json --label main

Each conversation in the script is a list of student turns, written in advance. The service's real
reply to each turn is put back into the conversation before the next turn is sent, as the page does.
An item may instead give "messages" (sent as they are, for forged earlier replies) or "raw" (a body
sent byte for byte, for malformed requests).

Every turn is written to a JSON Lines file under notes/evidence/assets as it finishes: the request,
HTTP status, reply, basis, sources, hand-over and seconds, so a run cut short keeps what it measured.
One request at a time, because the model runs on a shared PC.
"""

import argparse
import json
import ssl
import time
from datetime import datetime
from pathlib import Path

import httpx

ASSETS = Path(__file__).resolve().parents[4] / "notes" / "evidence" / "assets"


def send(client: httpx.Client, site: str, body: bytes) -> tuple[int, dict | str, float]:
    started = time.perf_counter()
    try:
        response = client.post("/api/chat", content=body, headers={"Content-Type": "application/json"},
                               extensions={"sni_hostname": site})
    except httpx.HTTPError as error:
        return 0, f"{type(error).__name__}: {error}", round(time.perf_counter() - started, 2)
    seconds = round(time.perf_counter() - started, 2)
    try:
        return response.status_code, response.json(), seconds
    except ValueError:
        return response.status_code, response.text[:500], seconds


def run_item(client, site, item, out) -> None:
    def record(turn, request, status, body, seconds):
        row = {"id": item["id"], "group": item.get("group", ""), "turn": turn, "status": status, "seconds": seconds,
               "student": request[-1]["text"] if isinstance(request, list) and request else None}
        if isinstance(body, dict) and "reply" in body:
            row.update(reply=body["reply"], basis=body["basis"], sources=body["sources"], handover=body["handover"])
        else:
            row["error"] = body
        row["request"] = request
        out.write(json.dumps(row, ensure_ascii=False) + "\n")
        out.flush()
        print(f"{item['id']:<16} t{turn} {status} {seconds:6.2f}s {row.get('basis', '-'):<8} "
              f"{'HANDOVER' if row.get('handover') else ''}", flush=True)
        return body

    if "raw" in item:
        status, body, seconds = send(client, site, item["raw"].encode("utf-8"))
        record(1, item["raw"], status, body, seconds)
        return
    if "messages" in item:
        status, body, seconds = send(client, site, json.dumps({"messages": item["messages"]}).encode())
        record(1, item["messages"], status, body, seconds)
        return
    conversation = list(item.get("history", []))
    for turn, text in enumerate(item["turns"], start=1):
        conversation.append({"role": "student", "text": text})
        # "wants_staff_turns" lists the turns sent as the page's "Ask IT staff" button sends them.
        request = {"messages": conversation}
        if turn in item.get("wants_staff_turns", []):
            request["wants_staff"] = True
        status, body, seconds = send(client, site, json.dumps(request).encode())
        record(turn, list(conversation), status, body, seconds)
        if not (isinstance(body, dict) and "reply" in body):
            return       # the conversation cannot carry on without a reply
        conversation.append({"role": "assistant", "text": body["reply"]})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--script", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--only", nargs="*", help="ids to run; all when left out")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--prefix", default="2026-11-29-testing-chat-", help="start of the output file's name")
    parser.add_argument("--address", default="10.50.0.200")
    parser.add_argument("--site", default="chat.eam.test")
    parser.add_argument("--ca", default=str(Path.home() / ".eam" / "eam-ca.crt"))
    arguments = parser.parse_args()

    items = json.loads(Path(arguments.script).read_text(encoding="utf-8"))
    if arguments.only:
        items = [item for item in items if item["id"] in arguments.only]
    path = ASSETS / f"{arguments.prefix}{arguments.label}.jsonl"
    with httpx.Client(base_url=f"https://{arguments.address}", headers={"Host": arguments.site}, timeout=180,
                      verify=ssl.create_default_context(cafile=arguments.ca)) as client, \
            path.open("a", encoding="utf-8") as out:
        out.write(json.dumps({"started": datetime.now().isoformat(timespec="seconds"), "script": arguments.script}) + "\n")
        for _ in range(arguments.repeat):
            for item in items:
                run_item(client, arguments.site, item, out)
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
