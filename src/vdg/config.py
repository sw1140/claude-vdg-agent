"""Runtime configuration — single source of truth for env-driven settings.

Reads values from environment variables (see ``.env.example``) and exposes
them as a typed ``Settings`` model. All other modules should import settings
from here rather than reading ``os.environ`` directly.

Related:
- SEC-005 (secret handling)
- A-002 (LLM availability)
- A-003 (storage)
"""

from __future__ import annotations


class Settings:
    """Lazy-loaded runtime settings.

    Implementation note: prefer pydantic-settings or a plain dataclass with
    ``os.environ.get`` here. Avoid global mutable state — return a frozen
    instance from ``get_settings()``.
    """

    def __init__(self) -> None:
        raise NotImplementedError("config.Settings — Phase 2 MVP")


def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    raise NotImplementedError("config.get_settings — Phase 2 MVP")
