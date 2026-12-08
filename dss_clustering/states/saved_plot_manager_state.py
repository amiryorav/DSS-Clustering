"""List, preview and delete saved plots (local SQLite only)."""

from __future__ import annotations

import asyncio

import reflex as rx
from plotly.graph_objects import Figure

from dss_clustering.database_url import using_local_sqlite
from dss_clustering.pipeline.plot_snapshot import KIND_3D, KIND_DENDROGRAM
from dss_clustering.pipeline.saved_plot_figures import (
    describe_saved_plot,
    figure_from_3d,
    figure_from_tree,
)
from dss_clustering.repository import (
    delete_saved_plot,
    get_saved_plot,
    list_saved_plots,
)

FILTER_ALL = "all"


class SavedPlotManagerState(rx.State):
    """Popup that lists saved plots and previews one read-only."""

    is_open: bool = False
    kind_filter: str = FILTER_ALL
    plots: list[dict] = []
    status_message: str = ""

    selected_id: int = 0
    preview_name: str = ""
    preview_kind: str = ""
    preview_figure: Figure = Figure()
    preview_min_width: str = "100%"
    preview_lines: list[str] = []
    preview_error: str = ""

    pending_delete_id: int = 0

    @rx.var
    def visible_plots(self) -> list[dict]:
        if self.kind_filter == FILTER_ALL:
            return self.plots
        return [p for p in self.plots if p["kind"] == self.kind_filter]

    @rx.var
    def has_preview(self) -> bool:
        return self.selected_id > 0 and bool(self.preview_kind)

    def _clear_preview(self) -> None:
        self.selected_id = 0
        self.preview_name = ""
        self.preview_kind = ""
        self.preview_figure = Figure()
        self.preview_min_width = "100%"
        self.preview_lines = []
        self.preview_error = ""

    async def _reload(self) -> None:
        try:
            self.plots = await asyncio.to_thread(list_saved_plots)
        except Exception as exc:  # noqa: BLE001
            self.plots = []
            self.status_message = f"Could not read saved plots: {exc}"

    @rx.event
    async def open_manager(self):
        if not using_local_sqlite():
            return
        self.status_message = ""
        self.pending_delete_id = 0
        self.is_open = True
        await self._reload()

    @rx.event
    def set_open(self, value: bool):
        self.is_open = bool(value)
        if not self.is_open:
            self.pending_delete_id = 0

    @rx.event
    def set_kind_filter(self, value: str | list[str]):
        picked = value[0] if isinstance(value, list) else value
        if picked in (FILTER_ALL, KIND_3D, KIND_DENDROGRAM):
            self.kind_filter = picked
            self.pending_delete_id = 0

    @rx.event
    async def preview_plot(self, plot_id: int):
        if not using_local_sqlite():
            return
        self.pending_delete_id = 0
        self.status_message = ""
        try:
            saved = await asyncio.to_thread(get_saved_plot, int(plot_id))
        except Exception as exc:  # noqa: BLE001
            self._clear_preview()
            self.status_message = f"Could not open the saved plot: {exc}"
            return
        if saved is None:
            self._clear_preview()
            self.status_message = "That saved plot no longer exists."
            await self._reload()
            return

        self._clear_preview()
        self.selected_id = int(saved["id"])
        self.preview_name = saved["name"]
        self.preview_kind = saved["kind"]
        data, config = saved["data"], saved["config"]
        self.preview_lines = describe_saved_plot(saved["kind"], config, data)
        try:
            if saved["kind"] == KIND_3D:
                self.preview_figure, _hidden = figure_from_3d(
                    data, plot_id=self.selected_id
                )
            else:
                figure, width = figure_from_tree(data, config)
                self.preview_figure = figure
                self.preview_min_width = f"{width}px"
        except Exception as exc:  # noqa: BLE001
            self.preview_figure = Figure()
            self.preview_error = f"This plot could not be redrawn: {exc}"

    @rx.event
    def ask_delete(self, plot_id: int):
        self.pending_delete_id = int(plot_id)

    @rx.event
    def cancel_delete(self):
        self.pending_delete_id = 0

    @rx.event
    async def confirm_delete(self, plot_id: int):
        if not using_local_sqlite():
            return
        self.pending_delete_id = 0
        try:
            removed = await asyncio.to_thread(delete_saved_plot, int(plot_id))
        except Exception as exc:  # noqa: BLE001
            self.status_message = f"Delete failed: {exc}"
            return
        if int(plot_id) == self.selected_id:
            self._clear_preview()
        self.status_message = (
            "Saved plot deleted." if removed else "That saved plot was already gone."
        )
        await self._reload()
