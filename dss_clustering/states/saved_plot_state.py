"""Save a named plot (3D map or dendrogram) to the local SQLite database."""

from __future__ import annotations

import asyncio

import reflex as rx

from dss_clustering.database_url import using_local_sqlite
from dss_clustering.pipeline.plot_snapshot import (
    KIND_3D,
    KIND_DENDROGRAM,
    build_config,
)
from dss_clustering.repository import DuplicateNameError, save_plot
from dss_clustering.states.dendrogram_state import DendrogramState
from dss_clustering.states.plot_state import PlotState
from dss_clustering.states.saved_config_state import SavedConfigState

MAX_NAME_LENGTH = 80


def validate_plot_name(raw: str) -> tuple[str, str]:
    """Return ``(clean_name, error)``; the error is empty when the name is fine."""
    name = (raw or "").strip()
    if not name:
        return "", "Enter a name for this plot."
    if len(name) > MAX_NAME_LENGTH:
        return "", f"Use at most {MAX_NAME_LENGTH} characters for the name."
    return name, ""


class SavedPlotState(rx.State):
    """Name inputs and save status for the 3D map and the dendrogram."""

    name_3d: str = ""
    name_tree: str = ""
    status_3d: str = ""
    status_tree: str = ""
    status_3d_ok: bool = False
    status_tree_ok: bool = False

    @rx.event
    def set_name_3d(self, value: str):
        self.name_3d = value

    @rx.event
    def set_name_tree(self, value: str):
        self.name_tree = value

    async def _analysis(self) -> dict:
        saved = await self.get_state(SavedConfigState)
        config = await saved._snapshot()
        return config.to_dict()

    async def _store(
        self,
        kind: str,
        name: str,
        plot: dict,
        data: dict,
        n_items: int,
    ) -> str:
        """Write the plot and return an error message, or '' on success."""
        config = build_config(kind, await self._analysis(), plot)
        try:
            await asyncio.to_thread(save_plot, name, kind, config, data, n_items)
        except DuplicateNameError:
            return f"A {_kind_label(kind)} named '{name}' is already saved. Choose another name."
        except Exception as exc:  # noqa: BLE001
            return f"Save failed: {exc}"
        return ""

    @rx.event
    async def save_3d_plot(self):
        self.status_3d_ok = False
        if not using_local_sqlite():
            self.status_3d = "Saving plots needs the local SQLite database."
            return
        name, error = validate_plot_name(self.name_3d)
        if error:
            self.status_3d = error
            return
        plot_state = await self.get_state(PlotState)
        snapshot = await plot_state.snapshot_3d()
        if snapshot is None:
            self.status_3d = "There is no single-view 3D plot to save yet."
            return
        plot, data, n_items = snapshot
        error = await self._store(KIND_3D, name, plot, data, n_items)
        if error:
            self.status_3d = error
            return
        self.status_3d = f"Saved 3D plot '{name}' ({n_items} books)."
        self.status_3d_ok = True
        self.name_3d = ""

    @rx.event
    async def save_tree_plot(self):
        self.status_tree_ok = False
        if not using_local_sqlite():
            self.status_tree = "Saving plots needs the local SQLite database."
            return
        name, error = validate_plot_name(self.name_tree)
        if error:
            self.status_tree = error
            return
        dendro = await self.get_state(DendrogramState)
        snapshot = await dendro.snapshot_tree()
        if snapshot is None:
            self.status_tree = "There is no dendrogram to save yet."
            return
        plot, data, n_items = snapshot
        error = await self._store(KIND_DENDROGRAM, name, plot, data, n_items)
        if error:
            self.status_tree = error
            return
        self.status_tree = f"Saved dendrogram '{name}' ({n_items} books)."
        self.status_tree_ok = True
        self.name_tree = ""


def _kind_label(kind: str) -> str:
    return "3D plot" if kind == KIND_3D else "dendrogram"
