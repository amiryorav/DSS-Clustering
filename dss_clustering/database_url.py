"""Resolve DATABASE_URL without changing a SQLite file URL.

Cloud keeps a Postgres URL. A local process can set
``DATABASE_URL=sqlite:///data/local.sqlite`` before startup; ``load_dotenv``
does not override a variable that is already set.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

_POSTGRES_PREFIXES = (
    "postgresql+psycopg://",
    "postgresql://",
    "postgres://",
)


def database_url() -> str | None:
    """Driver-qualified URL, or None when DATABASE_URL is unset.

    Postgres URLs are pinned to psycopg2. A ``sqlite:`` URL is returned as-is.
    """
    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        return None
    if url.startswith("sqlite:"):
        return url
    for prefix in _POSTGRES_PREFIXES:
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix) :]
    return url


def using_local_sqlite() -> bool:
    """True when this process was started against the local SQLite file."""
    url = database_url() or ""
    return url.startswith("sqlite:")
