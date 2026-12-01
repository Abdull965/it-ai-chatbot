"""The load tool must record a refusal it cannot read, not stop. A plain-text "Bad Gateway" from the
entry point, sent while a node was dying, once ended an eleven-minute run and lost every row."""
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "end_to_end"))
from load_http import refusal_code  # noqa: E402


def test_service_refusal_gives_its_code():
    assert refusal_code(httpx.Response(503, json={"code": "busy"})) == "busy"


def test_plain_text_refusal_from_the_entry_point_is_recorded():
    assert refusal_code(httpx.Response(502, text="Bad Gateway")) == "entry-point"


def test_empty_refusal_is_recorded():
    assert refusal_code(httpx.Response(504)) == "entry-point"
