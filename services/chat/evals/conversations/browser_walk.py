"""Walks the live chat page in headless Chromium the way a student would, and saves screenshots.

    python evals/conversations/browser_walk.py

Three turns about Wi-Fi, then "Ask IT staff", "No, keep trying", one more turn, "Ask IT staff" again
and "Yes, pass it on" to show the form. It never presses "Send to IT staff", so no ticket is made.
Each step is checked; a step that fails is recorded and the walk stops. What was seen is written
to notes/evidence/assets/2026-11-29-testing-chat-browser.json, screenshots to report-pack/screenshots/drafts.
"""

import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[4]
SHOTS = ROOT / "report-pack" / "screenshots" / "drafts"
OUT = ROOT / "notes" / "evidence" / "assets" / "2026-11-29-testing-chat-browser.json"
ASSISTANT = ".message.assistant"
CARD = ".handover"
TURNS = ["my laptop won't connect to the wifi", "It's Windows 11. It says no internet, secured.",
         "I've already restarted the laptop and the router."]


def main() -> None:
    log: list[dict] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--host-resolver-rules=MAP chat.eam.test 10.50.0.200"])
        page = browser.new_page(ignore_https_errors=True, viewport={"width": 1100, "height": 1000})
        expect.set_options(timeout=120_000)

        def ask(text: str) -> None:
            before = page.locator(ASSISTANT).count()
            started = time.perf_counter()
            page.fill("#message", text)
            page.click("#send")
            expect(page.locator(ASSISTANT)).to_have_count(before + 1)
            last = page.locator(ASSISTANT).last
            log.append({"step": f"ask: {text}", "seconds": round(time.perf_counter() - started, 2),
                        "reply": last.inner_text(), "basis_line": last.locator(".basis").all_inner_texts(),
                        "cards": page.locator(CARD).count()})

        try:
            page.goto("https://chat.eam.test/")
            for text in TURNS:
                ask(text)
            page.screenshot(path=str(SHOTS / "2026-11-29-testing-three-turns.png"), full_page=True)

            before = page.locator(ASSISTANT).count()
            page.click("#ask-staff")
            expect(page.locator(ASSISTANT)).to_have_count(before + 1)
            card = page.locator(CARD).last
            expect(card.get_by_role("button", name="No, keep trying")).to_be_visible()
            log.append({"step": "ask staff (1)", "reply": page.locator(ASSISTANT).last.inner_text(), "card": card.inner_text()})
            page.screenshot(path=str(SHOTS / "2026-11-29-testing-yes-no-card.png"), full_page=True)

            card.get_by_role("button", name="No, keep trying").click()
            log.append({"step": "no, keep trying", "card_after": card.inner_text()})
            ask("OK, what else can I try?")
            page.screenshot(path=str(SHOTS / "2026-11-29-testing-kept-trying.png"), full_page=True)

            before = page.locator(ASSISTANT).count()
            page.click("#ask-staff")
            expect(page.locator(ASSISTANT)).to_have_count(before + 1)
            card = page.locator(CARD).last
            card.get_by_role("button", name="Yes, pass it on").click()
            expect(card.get_by_label("Email address for IT staff to reply to")).to_be_visible()
            log.append({"step": "yes, pass it on", "card": card.inner_text()})
            card.scroll_into_view_if_needed()
            page.screenshot(path=str(SHOTS / "2026-11-29-testing-handover-form.png"), full_page=True)
            log.append({"step": "done", "ok": True})
        except Exception as error:     # record how far it got rather than lose the log
            log.append({"step": "failed", "error": f"{type(error).__name__}: {error}"[:1500]})
            page.screenshot(path=str(SHOTS / "2026-11-29-testing-failure.png"), full_page=True)
        finally:
            OUT.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
            browser.close()
    print(json.dumps(log, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
