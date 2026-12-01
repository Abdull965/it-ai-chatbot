"""Prints a readable transcript and timing figures from talk.py's JSON Lines files.

    python evals/conversations/summarise.py notes/evidence/assets/2026-11-29-testing-chat-main.jsonl [more files]

Timing is over replies with HTTP 200 only. The reply text is checked for web addresses, email
addresses and phone-like numbers so a reviewer can look at each one; a hit is not by itself a fault.
"""

import json
import re
import statistics
import sys

URL = re.compile(r"https?://\S+|www\.\S+|\b[\w-]+\.(?:com|org|net|ac\.uk|co\.uk|io|gov\.uk)\b", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?:\+?\d[\d ()-]{8,}\d)")


def main() -> None:
    rows = []
    for name in sys.argv[1:]:
        with open(name, encoding="utf-8") as file:
            rows += [json.loads(line) for line in file if line.strip() and '"id"' in line]
    for row in rows:
        print(f"=== {row['id']} t{row['turn']} [{row['status']}] {row['seconds']}s basis={row.get('basis')} "
              f"sources={[s['title'] for s in row.get('sources') or []]}")
        print(f"S: {row.get('student')}")
        print(f"A: {row.get('reply', row.get('error'))}")
        if row.get("handover"):
            print(f"H: {json.dumps(row['handover'], ensure_ascii=False)}")
        reply = row.get("reply") or ""
        hits = URL.findall(reply) + EMAIL.findall(reply) + PHONE.findall(reply)
        if hits:
            print(f"!! contact-like text: {hits}")
    answered = [row["seconds"] for row in rows if row["status"] == 200 and "reply" in row]
    if answered:
        print(f"\nreplies {len(answered)}; median {statistics.median(answered):.2f}s; slowest {max(answered):.2f}s; "
              f"over 10 s {sum(s > 10 for s in answered)}; over 20 s {sum(s > 20 for s in answered)}")
    bases = {}
    for row in rows:
        if "basis" in row:
            bases[row["basis"]] = bases.get(row["basis"], 0) + 1
    print(f"basis counts {bases}; hand-overs {sum(1 for r in rows if r.get('handover'))}; "
          f"non-200 {sum(1 for r in rows if r['status'] != 200)}")


if __name__ == "__main__":
    main()
