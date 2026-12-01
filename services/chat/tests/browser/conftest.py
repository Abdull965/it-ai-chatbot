"""Runs the real chat service on a local port for the browser tests, with a stand-in model and search.

The page, the HTTP layer and everything in between are the real ones. Only the language model and the
help-page search are replaced, by stand-ins that answer according to a word in the student's message,
so each test can ask for the behaviour it needs ("locked" gets an offer of IT staff, "outage" gets a
failure, "slow" gets advice from the model's own knowledge; the full list is REPLIES below).

The service asks the model up to three things for each message (answer.py): the reply, a second
reading of that reply, and, if the reply offers IT staff, the note staff would be given. The stand-in
tells them apart by the tool on offer. When the student presses "Ask IT staff" the service asks only
for the note.
"""

import asyncio
import socket
import threading
import time

import pytest
import uvicorn

from chat.conversation import Passage
from chat.database import StoreUnavailable
from chat.llm.base import ModelReply, ModelUnavailable
from chat.retrieval import SearchResult
from chat.web.app import create_app
from fakes import handover_note, second_reading

WIFI_PAGE = Passage("Connect to Wi-Fi", "https://help.example.test/wifi", "Forget the network, then join again.", "CC BY-SA 3.0")
# A help page whose title and address were written to attack the reader's browser.
HOSTILE_PAGE = Passage("<img src=x onerror=\"window.attacked=true\">", "javascript:window.attacked=true", "text", "<b>licence</b>")

STEPS = (
    "Here is how to reconnect:\n\n"
    "1. Open **Settings** and choose `Wi-Fi`.\n"
    "2. Select the network and choose **Forget**.\n"
    "Note: this removes the saved password.\n"
    "3. Join the network again.\n"
    "- Use your full username.\n"
)
HOSTILE_REPLY = "<script>window.attacked=true</script><img src=x onerror=\"window.attacked=true\"> **<i>bold</i>** [link](javascript:window.attacked=true)"
OFFER = "Unlocking an account needs a member of IT staff. I can pass it to them for you. Would you like that?"
GENERAL = "Restart the laptop, then close the apps you are not using."
MIXED = "Forget the network, then join again. If it still drops, restart the router."
QUESTION = "Hello. What is going wrong?"
UNHELPFUL = "Before that, could you tell me a bit more about the problem?"
NOTE = handover_note("The student's university account is locked.", "account_sign_in", ["Waited 30 minutes"])

# A word in the student's latest message, the reply it gets, and what the second reading says of that
# reply. The first word found wins; a message with none of them gets the steps from the help page.
REPLIES = [
    ("locked", OFFER, second_reading(advice=False, offers_staff=True)),
    # The sentence the "Ask IT staff" button writes, when it reaches the model as an ordinary message.
    # This model asks a question instead of offering staff, so a card can only come from the service.
    ("member of it staff", UNHELPFUL, second_reading(advice=False)),
    ("hostile", HOSTILE_REPLY, second_reading(1)),
    ("slow", GENERAL, second_reading()),
    ("drops", MIXED, second_reading(1, beyond=True)),
    ("hello", QUESTION, second_reading(advice=False)),
    ("", STEPS, second_reading(1)),
]


class Stage:
    """What the stand-ins saw, and a gate a test can close to hold a reply back.

    `conversations` has one entry for each reply the model was asked to write: the conversation as it
    was given. `readings` counts the second readings, and `notes` has the chat as it was given each time
    the model was asked for the note for staff. `model_down` makes every call to the model fail.
    Closing `midway` stops the model half way through writing a reply, until it is opened again.
    """

    def __init__(self) -> None:
        self.conversations: list[list[str]] = []
        self.readings = 0
        self.notes: list[str] = []
        self.tickets: list = []
        self.model_down = False
        self.gate = threading.Event()
        self.gate.set()
        self.midway = threading.Event()
        self.midway.set()

    def reset(self) -> None:
        self.conversations.clear()
        self.readings = 0
        self.notes.clear()
        self.tickets.clear()
        self.model_down = False
        self.gate.set()
        self.midway.set()


class StandInTickets:
    """Remembers each ticket. An address at "outage.test" stands for the database being down."""

    def __init__(self, stage: Stage) -> None:
        self._stage = stage

    async def create(self, ticket) -> str:
        if ticket.contact_email.endswith("@outage.test"):
            raise StoreUnavailable("connection refused")
        self._stage.tickets.append(ticket)
        return "IT-7K3F-Q9XD"


class StandInModel:
    def __init__(self, stage: Stage) -> None:
        self._stage = stage

    async def complete(self, messages, tools) -> ModelReply:
        on_offer = [tool["function"]["name"] for tool in tools]
        if on_offer == ["report_basis"]:
            self._stage.readings += 1
            return self._second_reading(messages[-1]["content"])
        if on_offer == ["offer_handover"]:
            self._stage.notes.append(messages[-1]["content"])
            await self._held_then_reachable()
            return NOTE
        return await self._reply(messages)

    async def stream(self, messages, tools):
        """The same reply a word at a time, as the real model sends it, and then whole."""
        reply = await self.complete(messages, tools)
        words = reply.text.split(" ")
        for position, word in enumerate(words):
            if position == len(words) // 2:
                while not self._stage.midway.is_set():
                    await asyncio.sleep(0.02)
            yield word if position == 0 else " " + word
        yield reply

    async def _held_then_reachable(self) -> None:
        while not self._stage.gate.is_set():
            await asyncio.sleep(0.02)
        if self._stage.model_down:
            raise ModelUnavailable("connection refused")

    async def _reply(self, messages) -> ModelReply:
        # Everything after the instructions, minus the library results: the conversation as the model was given it.
        said = [message["content"] for message in messages[1:] if not message["content"].startswith("Library results")]
        self._stage.conversations.append(said)
        latest = said[-1].lower()
        await self._held_then_reachable()
        if "outage" in latest:
            raise ModelUnavailable("connection refused")
        return ModelReply(text=next(reply for word, reply, _ in REPLIES if word in latest))

    @staticmethod
    def _second_reading(asked: str) -> ModelReply:
        """The reading that goes with whichever of our replies is being read."""
        return next(reading for _, reply, reading in REPLIES if reply.strip() in asked)


class StandInSearch:
    async def search(self, query: str) -> SearchResult:
        page = HOSTILE_PAGE if "hostile" in query.lower() else WIFI_PAGE
        return SearchResult(passages=[page], nearest_distance=0.3)


async def _ready() -> None:
    return None


@pytest.fixture(scope="session")
def stage() -> Stage:
    return Stage()


@pytest.fixture(scope="session")
def service(stage: Stage) -> str:
    """The address of a running copy of the service."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    app = create_app(StandInModel(stage), StandInSearch(), StandInTickets(stage), check_ready=_ready, max_in_flight=2)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("the test copy of the chat service did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def chat(page, service: str, stage: Stage):
    """The chat page, open and ready, with anything the browser complained about collected."""
    stage.reset()
    complaints: list[str] = []
    page.on("console", lambda message: complaints.append(message.text) if message.type in ("error", "warning") else None)
    page.on("pageerror", lambda error: complaints.append(str(error)))
    page.goto(service + "/")
    page.complaints = complaints
    yield page
    stage.gate.set()
    stage.midway.set()
