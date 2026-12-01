"""Starts the chat service:   python -m chat.web

Settings come from the environment (see settings.py). The service stops with a clear message if the
database cannot be reached at start-up; in the cluster, Kubernetes then starts it again.
"""

import logging
import sys

import uvicorn

from chat.embedding import OllamaEmbedder
from chat.database import StoreUnavailable
from chat.knowledge.store import PostgresStore
from chat.llm.ollama import OllamaModel
from chat.page_check import CheckedSearch
from chat.retrieval import Retriever
from chat.runtime import run
from chat.tickets.store import PostgresTickets
from chat.web.app import create_app
from chat.web.settings import Settings, SettingsError


async def serve(settings: Settings) -> None:
    model = OllamaModel(settings.ollama_url, settings.chat_model)
    embedder = OllamaEmbedder(settings.ollama_url)
    try:
        async with PostgresStore(settings.database_url) as store:
            # The help pages and the tickets share the one pool of database connections.
            # The tables are made beforehand by "python -m chat.schema", under a different login.
            # This service's login cannot create or change a table.
            tickets = PostgresTickets(store)
            app = create_app(model, CheckedSearch(Retriever(embedder, store), model), tickets, check_ready=store.count, max_in_flight=settings.max_in_flight)
            await uvicorn.Server(uvicorn.Config(
                app,
                host=settings.host,
                port=settings.port,
                # No need to tell every visitor which web server and version this is.
                server_header=False,
                # The request log would record each student's network address. Our own log line per chat is enough.
                access_log=False,
                # No limit on open connections is set here. The web server's own limit was tried and
                # removed: once it is passed it turns away every request, not just the extra ones.
                # Limits on connections belong at the cluster's entry point.
            )).serve()
    finally:
        await model.close()
        await embedder.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        run(serve(Settings.from_environment()))
    except (SettingsError, StoreUnavailable) as problem:
        sys.exit(f"The chat service could not start. {problem}")


if __name__ == "__main__":
    main()
