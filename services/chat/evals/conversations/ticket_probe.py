"""Sends exactly two POST /api/tickets to the live service and records both answers.

    python evals/conversations/ticket_probe.py

1. A hand-over note tampered with in the browser to carry a phone number and a student number:
   the service should refuse it (422) and store nothing.
2. The genuine note the service itself offered for a locked account (h07 in script.json), with a
   test address on example.test. It should be stored and a reference returned.

Close the ticket from step 2 afterwards with infra/platform/chat/Invoke-TicketTool.ps1 close <reference>.
Writes notes/evidence/assets/2026-11-29-testing-chat-tickets.json.
"""

import json
import ssl
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parents[4] / "notes" / "evidence" / "assets" / "2026-11-29-testing-chat-tickets.json"
GENUINE = {"category": "account_sign_in",
           "problem_summary": "The student's account is locked after multiple failed sign-in attempts and remains locked even after waiting 30 minutes.",
           "steps_tried": ["Tried signing in five times", "Waited 30 minutes"]}
TAMPERED = {**GENUINE, "problem_summary": "Account locked. Call the student on 07700 900123, student number 31045678."}


def main() -> None:
    results = []
    with httpx.Client(base_url="https://10.50.0.200", headers={"Host": "chat.eam.test"}, timeout=60,
                      verify=ssl.create_default_context(cafile=str(Path.home() / ".eam" / "eam-ca.crt"))) as client:
        for name, note in (("tampered", TAMPERED), ("genuine", GENUINE)):
            body = {"handover": note, "contact_email": "tester@example.test", "include_conversation": False}
            response = client.post("/api/tickets", json=body, extensions={"sni_hostname": "chat.eam.test"})
            results.append({"case": name, "status": response.status_code, "body": response.json()})
    OUT.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
