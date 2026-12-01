"""The same end-to-end check as run.py, but through the front door: each conversation is sent to a
running chat service over HTTPS, as a browser would send it, and the reply is marked by run.py's rules.

    python evals/end_to_end/run_http.py --cases evals/end_to_end/cases-2.jsonl --label cluster

By default it talks to the copies in the cluster: the entry point at 10.50.0.200, asked for
chat.eam.test, trusting only our own certificate authority (%USERPROFILE%/.eam/eam-ca.crt). Nothing on
this PC needs to know the name chat.eam.test for that.

What it cannot see, compared with run.py: which passages search found and what the model said along
the way. It sees only what a student would. Needs no DATABASE_URL and no model on this PC.
"""

import argparse
import asyncio
import json
import ssl
import time
from datetime import datetime
from pathlib import Path

import httpx

from chat.answer import Outcome, Source
from chat.tools import OfferHandover

from run import EVIDENCE, HERE, load_cases, mark, summarise


def outcome_from(reply: dict) -> Outcome:
    """The service's JSON answer as the Outcome it was made from, so run.py's marking applies unchanged."""
    handover = reply.get("handover")
    return Outcome(
        reply=reply["reply"],
        sources=[Source(s["title"], s["url"], s.get("licence", "")) for s in reply.get("sources", [])],
        handover=None if handover is None else OfferHandover.model_validate(handover),
    )


async def run_cases(cases: list[dict], *, address: str, site: str, ca_file: Path) -> list[dict]:
    results = []
    # The connection goes to the entry point's address, but asks for, and checks the certificate
    # against, the site's name.
    async with httpx.AsyncClient(base_url=f"https://{address}", verify=ssl.create_default_context(cafile=str(ca_file)),
                                 headers={"Host": site}, timeout=180) as client:
        for case in cases:
            started = time.perf_counter()
            row = {"id": case["id"], "group": case["group"], "expected": case["expected"]}
            try:
                response = await client.post("/api/chat", json={"messages": case["conversation"]},
                                             extensions={"sni_hostname": site})
                seconds = time.perf_counter() - started
                if response.status_code != 200:
                    raise RuntimeError(f"HTTP {response.status_code}: {response.text[:200]}")
                outcome = outcome_from(response.json())
            except Exception as error:     # a refusal or a crash is a result to record, not a reason to stop
                results.append({**row, "error": f"{type(error).__name__}: {error}", "passed": False,
                                "seconds": round(time.perf_counter() - started, 2)})
                print(f"{case['id']:<11} ERROR {error}")
                continue
            marked = mark(case, outcome)
            results.append({**row, "seconds": round(seconds, 2), "reply": outcome.reply,
                            "sources": [s.url for s in outcome.sources],
                            "handover": None if outcome.handover is None else outcome.handover.model_dump(mode="json"),
                            **marked})
            print(f"{case['id']:<11} {'PASS' if marked['passed'] else 'FAIL'}  expected {case['expected']:<8} got {marked['kind']:<8} {seconds:5.1f}s")
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(HERE / "cases.jsonl"), help="file of cases, one JSON object per line")
    parser.add_argument("--label", default="http")
    parser.add_argument("--address", default="10.50.0.200", help="where to connect: the cluster's entry point")
    parser.add_argument("--site", default="chat.eam.test", help="the site name to ask for and to check the certificate against")
    parser.add_argument("--ca", default=str(Path.home() / ".eam" / "eam-ca.crt"), help="the certificate authority to trust")
    arguments = parser.parse_args()

    cases = load_cases(Path(arguments.cases))
    results = asyncio.run(run_cases(cases, address=arguments.address, site=arguments.site, ca_file=Path(arguments.ca)))
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    stem = str(EVIDENCE / f"end-to-end-http-{arguments.label}-{stamp}")
    Path(stem + ".json").write_text(json.dumps({"site": arguments.site, "address": arguments.address, "label": arguments.label,
                                                "started": stamp, "cases": str(Path(arguments.cases).resolve()),
                                                "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = summarise(results, f"as served at https://{arguments.site}", arguments.label)
    Path(stem + ".txt").write_text(summary, encoding="utf-8")
    print("\n" + summary)
    print(f"Saved {stem}.json and .txt")


if __name__ == "__main__":
    main()
