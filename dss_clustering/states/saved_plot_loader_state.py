"""Load every setting from a saved plot, then run the analysis (SQLite only)."""

from __future__ import annotations

import asyncio

import reflex as rx

from dss_clustering.database_url import using_local_sqlite
from dss_clustering.pipeline.plot_snapshot import restore_settings
from dss_clustering.repository import (
    existing_document_ids,
    get_saved_plot,
    list_saved_plots,
)
from dss_clustering.states.busy_state import BusyState
from dss_clustering.states.data_state import DataState
from dss_clustering.states.dendrogram_state import DendrogramState
from dss_clustering.states.feature_state import FeatureState
from dss_clustering.states.plot_state import PANEL_SINGLE, PlotState
from dss_clustering.states.saved_config_state import SavedConfigState


def option_label(plot: dict) -> str:
    """Drop-down text for one saved plot."""
    kind = "3D" if plot["kind"] == "3d" else "Tree"
    return f"{plot['name']} ({kind}, {plot['n_items']} books)"


class SavedPlotLoaderState(rx.State):
    """Drop-down of saved plots plus the Load and run action."""

    plots: list[dict] = []
    selected_id: str = ""
    status_message: str = ""
    is_loading: bool = False

    @rx.var
    def options(self) -> list[dict]:
        return [
            {"value": str(p["id"]), "label": option_label(p)} for p in self.plots
        ]

    @rx.var
    def can_load(self) -> bool:
        return bool(self.selected_id) and not self.is_loading

    async def _reload(self) -> None:
        if not using_local_sqlite():
            return
        try:
            self.plots = await asyncio.to_thread(list_saved_plots)
        except Exception as exc:  # noqa: BLE001
            self.plots = []
            self.status_message = f"Could not read saved plots: {exc}"
            return
        # A plot deleted elsewhere cannot stay selected.
        if self.selected_id and self.selected_id not in {
            str(p["id"]) for p in self.plots
        }:
            self.selected_id = ""

    @rx.event
    async def refresh_list(self):
        await self._reload()

    @rx.event
    async def on_open_change(self, is_open: bool):
        """Reload when the drop-down opens so a plot saved a moment ago shows."""
        if is_open:
            await self._reload()

    @rx.event
    def select_plot(self, value: str):
        self.selected_id = value or ""
        self.status_message = ""

    @rx.event
    async def load_and_run(self):
        if not using_local_sqlite() or not self.selected_id:
            return
        try:
            plot_id = int(self.selected_id)
            saved = await asyncio.to_thread(get_saved_plot, plot_id)
        except Exception as exc:  # noqa: BLE001
            self.status_message = f"Could not open the saved plot: {exc}"
            return
        if saved is None:
            self.status_message = "That saved plot no longer exists."
            self.selected_id = ""
            await self._reload()
            return
        try:
            known = await asyncio.to_thread(existing_document_ids)
            restored = restore_settings(saved, known)
        except Exception as exc:  # noqa: BLE001
            self.status_message = f"This saved plot could not be read: {exc}"
            return
        if not restored["analysis"].get("selected_document_ids"):
            self.status_message = "None of this plot's books exist any more."
            return

        self.is_loading = True
        self.status_message = f"Loading '{restored['name']}'…"
        busy = await self.get_state(BusyState)
        busy.begin(f"Loading '{restored['name']}'…")
        yield

        try:
            mode_changed = await self._apply(restored)
        except Exception as exc:  # noqa: BLE001
            busy.end()
            self.is_loading = False
            self.status_message = f"Load failed: {exc}"
            return

        note = ""
        if restored["dropped_books"]:
            note = f" {restored['dropped_books']} saved books no longer exist and were skipped."
        self.status_message = f"Loaded '{restored['name']}' — running the analysis.{note}"
        self.is_loading = False
        yield SavedConfigState.apply_config(restored["analysis"])
        if mode_changed:
            # The book list depends on the feature mode, so show the new one.
            yield DataState.load_documents
        yield BusyState.release

    async def _apply(self, restored: dict) -> bool:
        """Push colors and plot settings into the states. True if the feature
        mode differs from the current one."""
        data = await self.get_state(DataState)
        features = await self.get_state(FeatureState)
        dendro = await self.get_state(DendrogramState)
        plot = await self.get_state(PlotState)

        colors = restored["colors"]
        if colors["corpus_default_color"] is not None:
            data.corpus_default_color = {
                **data.corpus_default_color,
                **colors["corpus_default_color"],
            }
        data.document_color_override = dict(colors["document_color_override"])
        data.document_cluster_color_override = dict(
            colors["document_cluster_color_override"]
        )
        dendro.mark_ward_artifacts = bool(restored["mark_ward_artifacts"])

        settings = restored["plot"]
        if settings is not None:
            plot.method = settings["method"]
            plot.dim_x = settings["dim_x"]
            plot.dim_y = settings["dim_y"]
            plot.dim_z = settings["dim_z"]
            plot.umap_n_neighbors = settings["umap_n_neighbors"]
            plot.umap_min_dist = settings["umap_min_dist"]
            plot.tsne_perplexity = settings["tsne_perplexity"]
            plot.color_mode = settings["color_mode"]
            plot.label_mode = settings["label_mode"]
            plot.labeled_document_ids = list(settings["labeled_document_ids"])
            plot.hidden_document_ids = list(settings["hidden_document_ids"])
            angles = settings["camera_angles"]
            if angles is not None:
                azimuth, elevation, distance = angles
                plot.panel_azimuth = {**plot.panel_azimuth, PANEL_SINGLE: azimuth}
                plot.panel_elevation = {
                    **plot.panel_elevation,
                    PANEL_SINGLE: elevation,
                }
                plot.panel_distance = {**plot.panel_distance, PANEL_SINGLE: distance}
                plot.camera = plot._camera_for(PANEL_SINGLE)
                plot.panel_revision = {
                    **plot.panel_revision,
                    PANEL_SINGLE: int(plot.panel_revision.get(PANEL_SINGLE, 0)) + 1,
                }

        dendro_settings = restored.get("dendrogram")
        if dendro_settings is not None:
            plot.color_mode = dendro_settings["color_mode"]
            # Old "short" = show all (empty pins + empty rows → sync fills on redraw).
            # Old "hidden" = only labeled_cluster_ids.
            mode = dendro_settings.get("cluster_label_mode", "hidden")
            labeled = list(dendro_settings.get("labeled_cluster_ids") or [])
            dendro.cluster_label_mode = "hidden"
            if mode == "short":
                dendro.labeled_cluster_ids = []
                # Force first-paint sync so every living cluster starts labeled.
                dendro.cluster_rows = []
                dendro.cluster_label_anchors = []
                dendro.cluster_label_overlays = []
            else:
                dendro.labeled_cluster_ids = labeled
            dendro.cluster_color_override = dict(
                dendro_settings["cluster_color_override"]
            )
        return restored["analysis"].get("feature_mode") != features.mode
