"""Where the service finds its settings: the environment, never the code.

The same build then runs on a developer's PC and in the cluster, with only these values differing.
DATABASE_URL contains a password and comes from a Kubernetes secret; it is never written down here.
"""

import os
from dataclasses import dataclass


class SettingsError(Exception):
    """A setting is missing or unusable. The message says which one."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    ollama_url: str
    chat_model: str
    host: str
    port: int
    max_in_flight: int

    @classmethod
    def from_environment(cls, environment: dict[str, str] | None = None) -> "Settings":
        env = os.environ if environment is None else environment
        if not env.get("DATABASE_URL"):
            raise SettingsError("DATABASE_URL is not set. It says where the database is and how to sign in to it.")
        return cls(
            database_url=env["DATABASE_URL"],
            ollama_url=env.get("OLLAMA_URL", "http://127.0.0.1:11434"),
            chat_model=env.get("CHAT_MODEL", "qwen3.5:27b"),
            # Local-only unless told otherwise, so running it on a PC does not open it to the network.
            host=env.get("CHAT_HOST", "127.0.0.1"),
            port=_whole_number(env, "CHAT_PORT", default=8000, lowest=1, highest=65535),
            max_in_flight=_whole_number(env, "CHAT_MAX_IN_FLIGHT", default=8, lowest=1, highest=1000),
        )


def _whole_number(env: dict[str, str], name: str, *, default: int, lowest: int, highest: int) -> int:
    text = env.get(name)
    if text is None:
        return default
    if not text.isdecimal() or not lowest <= int(text) <= highest:
        raise SettingsError(f"{name} must be a whole number from {lowest} to {highest}, not '{text}'.")
    return int(text)
