"""Process environment visible to the UI at runtime (not compile time)."""

from __future__ import annotations

import reflex as rx

from dss_clustering.database_url import using_local_sqlite


class AppEnvState(rx.State):
    """Server-side env flags for ``rx.cond`` gates in the frontend."""

    @rx.var(cache=True)
    def is_local_sqlite(self) -> bool:
        """True when this backend process was started on the SQLite file."""
        return using_local_sqlite()
