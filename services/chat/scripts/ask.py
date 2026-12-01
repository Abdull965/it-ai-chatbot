"""Ask the chatbot one question from the command line, using the real database and the real model.

    python scripts/ask.py "my wifi keeps dropping out"

A development tool for seeing the whole path work without the web page. Needs DATABASE_URL
(see scripts/Connect-DevDatabase.ps1). OLLAMA_URL and CHAT_MODEL may be set; both have defaults.
"""

import os
import sys
import time

from chat.answer import respond
from chat.conversation import Message
from chat.embedding import OllamaEmbedder
from chat.knowledge.store import PostgresStore
from chat.llm.ollama import OllamaModel
from chat.page_check import CheckedSearch
from chat.retrieval import Retriever
from chat.runtime import run


async def ask(question: str) -> None:
    ollama_url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    model = OllamaModel(ollama_url, os.environ.get("CHAT_MODEL", "qwen3.5:27b"), timeout_seconds=180)
    embedder = OllamaEmbedder(ollama_url)
    async with PostgresStore(os.environ["DATABASE_URL"], timeout_seconds=30) as store:
        started = time.perf_counter()
        outcome = await respond(model, CheckedSearch(Retriever(embedder, store), model), [Message("student", question)])
        seconds = time.perf_counter() - started
    await model.close()
    await embedder.close()

    print(f"\nQ: {question}\n\n{outcome.reply}\n")
    for source in outcome.sources:
        print(f"  source: {source.title}  <{source.url}>")
    if outcome.handover:
        print(f"  hand-over offered ({outcome.handover.category.value}): {outcome.handover.problem_summary}")
    print(f"  [{outcome.searches} search(es), {seconds:.1f} s]")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not os.environ.get("DATABASE_URL"):
        sys.exit(__doc__)
    run(ask(sys.argv[1]))
