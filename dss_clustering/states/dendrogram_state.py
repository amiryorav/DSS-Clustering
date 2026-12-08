"""Dendrogram step: hierarchical clustering on the SVD embedding (spec §8.7)."""

from __future__ import annotations

import reflex as rx
from plotly.graph_objects import Figure

from dss_clustering.pipeline.dendrogram import (
    LINKAGE_AVERAGE,
    LINKAGE_WARD,
    METRIC_COSINE,
    METRIC_EUCLIDEAN,
    VIEW_ZOOM_MAX,
    VIEW_ZOOM_MIN,
    cluster_label_overlays,
    cluster_palette,
    clusters_as_dict,
    cut_clusters,
    default_cut_height,
    figure_min_width,
    fit_linkage,
    make_dendrogram_figure,
    max_cut_height,
    renumber_clusters_by_leaf_order,
    strip_cluster_label_annotations,
)

DENDRO_ZOOM_FACTOR = 1.25
from dss_clustering.colors import resolve_book_color
from dss_clustering.pipeline.plot_legend import (
    build_legend_model,
    legend_display_rows,
    legend_export_payload,
)
from dss_clustering.pipeline.plot_snapshot import KIND_DENDROGRAM, build_tree_data
from dss_clustering.pipeline.runtime import (
    DendrogramBundle,
    clear_dendrogram,
    get_dendrogram,
    get_embedding,
    put_dendrogram,
)
from dss_clustering.pipeline.metrics import (
    ward_artifact_document_ids as find_ward_artifact_document_ids,
)
from dss_clustering.states.busy_state import BusyState
from dss_clustering.states.data_state import FALLBACK_COLOR, DataState
from dss_clustering.states.svd_state import SVDState

# Kept for saved-plot snapshots (short = all labels; hidden = labeled_cluster_ids).
CLUSTER_LABEL_SHORT = "short"
CLUSTER_LABEL_HIDDEN = "hidden"


class DendrogramState(rx.State):
    """Ward / average dendrogram with live cut-height reclustering."""

    linkage_method: str = LINKAGE_WARD
    distance_metric: str = METRIC_EUCLIDEAN
    cut_height: float = 1.0
    # Slider position while dragging; only committed on release.
    cut_height_draft: float = 1.0
    max_height: float = 1.0

    is_running: bool = False
    has_tree: bool = False
    n_clusters: int = 0
    n_documents: int = 0
    ward_artifact_document_ids: list[int] = []
    leaf_document_ids: list[int] = []
    leaf_trace_index: int = -1
    # Only morphological.py marked Ward artifacts; lemma.py never did, and in
    # lemma space the criterion flags ~25% of books. FeatureState.set_mode flips
    # this with the mode.
    mark_ward_artifacts: bool = False
    # document_id str → cluster id
    cluster_of: dict[str, int] = {}
    # cluster id str → color (palette merged with cluster_color_override)
    cluster_color: dict[str, str] = {}
    # Per-cluster custom colors; feed branches, C-labels, and 3D color-by-cluster.
    cluster_color_override: dict[str, str] = {}
    # Snapshot compat only; live UI uses labeled_cluster_ids exclusively.
    cluster_label_mode: str = CLUSTER_LABEL_HIDDEN
    # Cluster ids (str) whose C-label is shown on the plot.
    labeled_cluster_ids: list[str] = []
    # All C-label positions (rebuilt with the tree).
    cluster_label_anchors: list[dict] = []
    # Currently shown HTML overlay rows (filtered from anchors by labeled ids).
    cluster_label_overlays: list[dict] = []
    # UI rows for the cluster list: id, label, color, has_label, has_override.
    cluster_rows: list[dict] = []
    # Click-to-color target for C-labels / cluster rows.
    cluster_color_picker_open: bool = False
    cluster_color_target_id: int = 0
    cluster_color_target_color: str = FALLBACK_COLOR
    status_message: str = "Run SVD to build the dendrogram."
    figure: Figure = Figure()
    # CSS min-width so leaf labels stay legible; the box scrolls past it.
    figure_min_width: str = "100%"
    # Live HTML / export legend sections from the colors actually drawn.
    legend_sections: list[dict] = []
    legend_rows: list[dict] = []
    # 1 = full tree; buttons tighten/widen axis ranges around the midpoint.
    view_zoom: float = 1.0
    # Bumped on zoom / cut / refit so Plotly applies new ranges (uirevision).
    view_revision: int = 0
    # Bumped to force Plotly.newPlot and drop orphaned SVG C-labels.
    plot_mount_epoch: int = 0

    def _token(self) -> str:
        return self.router.session.client_token

    def _reset_view_zoom(self) -> None:
        self.view_zoom = 1.0
        self.view_revision = int(self.view_revision) + 1

    @rx.var(cache=True)
    def metric_locked(self) -> bool:
        return self.linkage_method == LINKAGE_WARD

    @rx.var
    def cluster_labels_visible(self) -> bool:
        """Pinned overlays while Hide is on (uncached so Hide cannot go stale)."""
        return len(self.cluster_label_overlays) > 0

    @rx.var(cache=True)
    def cluster_label_export_json(self) -> str:
        """Annotation JSON for PNG/PDF export (HTML overlays are not in Plotly)."""
        import json

        anns = [
            {
                "x": row["x"],
                "y": row["y"],
                "text": row["text"],
                "showarrow": False,
                "xanchor": "center",
                "yanchor": "bottom",
                "yshift": 6,
                "font": {
                    "size": int(row["font_size"]),
                    "color": row["color"],
                    "weight": "bold",
                },
            }
            for row in self.cluster_label_overlays
        ]
        return json.dumps(anns)

    @rx.event
    def set_linkage(self, method: str | list[str]):
        value = method[0] if isinstance(method, list) else method
        if value not in (LINKAGE_WARD, LINKAGE_AVERAGE):
            return
        self.linkage_method = value
        if value == LINKAGE_WARD:
            self.distance_metric = METRIC_EUCLIDEAN
        return DendrogramState.refit

    @rx.event
    def set_mark_ward_artifacts(self, value: bool):
        self.mark_ward_artifacts = bool(value)
        return DendrogramState.refit

    @rx.event
    def set_metric(self, metric: str | list[str]):
        if self.linkage_method == LINKAGE_WARD:
            self.distance_metric = METRIC_EUCLIDEAN
            return
        value = metric[0] if isinstance(metric, list) else metric
        if value in (METRIC_EUCLIDEAN, METRIC_COSINE):
            self.distance_metric = value
            return DendrogramState.refit

    def _clamp_height(
        self, value: list[float | int] | float | int | str
    ) -> float | None:
        raw = value[0] if isinstance(value, list) else value
        try:
            h = float(raw)
        except (TypeError, ValueError):
            return None
        return max(0.0, min(h, self.max_height))

    @rx.event
    def set_cut_height_draft(self, value: list[float | int] | float | int | str):
        """Track the typed value without touching the clustering yet."""
        h = self._clamp_height(value)
        if h is not None:
            self.cut_height_draft = h

    @rx.event
    def set_cut_height(self, value: list[float | int] | float | int | str):
        """Apply a cut height; recolors only (no Z refit)."""
        h = self._clamp_height(value)
        if h is None:
            return
        self.cut_height_draft = h
        if h == self.cut_height:
            return
        self.cut_height = h
        self._reset_view_zoom()
        return DendrogramState.recolor

    @rx.event
    def zoom_in(self):
        self.view_zoom = min(VIEW_ZOOM_MAX, float(self.view_zoom) * DENDRO_ZOOM_FACTOR)
        self.view_revision = int(self.view_revision) + 1
        return DendrogramState.refresh_view

    @rx.event
    def zoom_out(self):
        self.view_zoom = max(VIEW_ZOOM_MIN, float(self.view_zoom) / DENDRO_ZOOM_FACTOR)
        self.view_revision = int(self.view_revision) + 1
        return DendrogramState.refresh_view

    @rx.event
    def reset_zoom(self):
        self._reset_view_zoom()
        return DendrogramState.refresh_view

    @rx.event
    async def refresh_view(self):
        """Redraw after zoom without a busy overlay."""
        if not self.has_tree:
            return
        if await self._redraw():
            yield self._purge_plotly_clabel_script()

    @rx.event
    async def refit(self):
        """Fit linkage from the current SVD embedding and draw the tree."""
        svd = await self.get_state(SVDState)
        data = await self.get_state(DataState)
        token = self._token()

        if not svd.has_embedding:
            clear_dendrogram(token)
            self.has_tree = False
            self.figure = Figure()
            self.legend_sections = []
            self.legend_rows = []
            self.cluster_of = {}
            self.cluster_color = {}
            self.cluster_rows = []
            self._clear_cluster_customizations()
            self.n_clusters = 0
            self.n_documents = 0
            self.ward_artifact_document_ids = []
            self.status_message = "Run SVD to build the dendrogram."
            return

        emb = get_embedding(token) or get_embedding(svd.router.session.client_token)
        if emb is None:
            clear_dendrogram(token)
            self.has_tree = False
            self.figure = Figure()
            self.legend_sections = []
            self.legend_rows = []
            self.status_message = "Embedding not found — re-run SVD."
            return

        if emb.embedding.shape[0] < 2:
            clear_dendrogram(token)
            self.has_tree = False
            self.figure = Figure()
            self.legend_sections = []
            self.legend_rows = []
            self.status_message = "Need at least 2 books for a dendrogram."
            return

        busy = await self.get_state(BusyState)
        busy.begin("Fitting hierarchical clustering…")
        self.is_running = True
        self.status_message = "Fitting hierarchical clustering…"
        # New tree — drop cut-scoped pins and cluster colors; reset view.
        self._clear_cluster_customizations()
        self._reset_view_zoom()
        # Flush before the blocking scipy call so the overlay is already up.
        yield

        try:
            method = self.linkage_method
            metric = (
                METRIC_EUCLIDEAN
                if method == LINKAGE_WARD
                else self.distance_metric
            )
            Z = fit_linkage(emb.embedding, method=method, metric=metric)
            self.ward_artifact_document_ids = (
                sorted(
                    find_ward_artifact_document_ids(
                        emb.embedding,
                        Z,
                        list(emb.document_ids),
                    )
                )
                if method == LINKAGE_WARD and self.mark_ward_artifacts
                else []
            )
            put_dendrogram(
                token,
                DendrogramBundle(
                    Z=Z,
                    document_ids=list(emb.document_ids),
                    linkage_method=method,
                    distance_metric=metric,
                    fingerprint=emb.fingerprint,
                ),
            )
            self.max_height = max_cut_height(Z)
            # Keep prior cut if still in range; otherwise pick a default.
            if self.cut_height <= 0 or self.cut_height > self.max_height:
                self.cut_height = default_cut_height(Z)
            else:
                self.cut_height = min(self.cut_height, self.max_height)
            self.cut_height_draft = self.cut_height

            self.has_tree = True
            self.n_documents = len(emb.document_ids)
            self.is_running = False
            yield DendrogramState.recolor
            yield BusyState.release
        except Exception as exc:  # noqa: BLE001
            clear_dendrogram(token)
            self.has_tree = False
            self.figure = Figure()
            self.cluster_of = {}
            self.cluster_color = {}
            self.cluster_rows = []
            self.n_clusters = 0
            self.ward_artifact_document_ids = []
            self.status_message = f"Dendrogram failed: {exc}"
            self.is_running = False
            busy.end()

    def _clear_cluster_customizations(self) -> None:
        self.cluster_color_override = {}
        self.labeled_cluster_ids = []
        self.cluster_label_anchors = []
        self.cluster_label_overlays = []
        self.cluster_color_picker_open = False

    def _prune_cluster_customizations(self, unique: list[int]) -> None:
        """Drop overrides for cluster ids that no longer exist at this cut."""
        alive = {str(cid) for cid in unique}
        if self.cluster_color_override:
            self.cluster_color_override = {
                k: v for k, v in self.cluster_color_override.items() if k in alive
            }
        if (
            self.cluster_color_picker_open
            and str(self.cluster_color_target_id) not in alive
        ):
            self.cluster_color_picker_open = False

    def _sync_labeled_cluster_ids(self, unique: list[int]) -> None:
        """Prune dead ids; default new clusters (and first paint) to shown."""
        alive = {str(cid) for cid in unique}
        prev_alive = {str(row["id"]) for row in self.cluster_rows}
        labeled = {k for k in self.labeled_cluster_ids if k in alive}
        if not prev_alive:
            if not labeled:
                labeled = set(alive)
        else:
            labeled |= alive - prev_alive
        self.labeled_cluster_ids = sorted(labeled, key=int)

    def _apply_cluster_label_visibility(self) -> None:
        """Filter cached anchors into overlays — never touches the Plotly figure."""
        pinned = {int(k) for k in self.labeled_cluster_ids if str(k).isdigit()}
        self.cluster_label_overlays = [
            row
            for row in self.cluster_label_anchors
            if int(row["id"]) in pinned
        ]

    def _bump_plot_mount(self) -> None:
        """Force rx.plotly remount so orphaned SVG C-labels cannot survive."""
        self.plot_mount_epoch = int(self.plot_mount_epoch) + 1

    def _purge_plotly_clabel_script(self):
        """Browser-side delete of orphaned cluster-labels traces/annotations."""
        from dss_clustering.export.plotly_client import (
            purge_cluster_label_annotations_script,
        )
        from dss_clustering.states.plot_state import plot_root_id

        return rx.call_script(
            purge_cluster_label_annotations_script(plot_root_id("dendrogram"))
        )

    @rx.event
    def toggle_cluster_label(self, cluster_id: int):
        """Show/hide this cluster's on-plot C-label."""
        key = str(cluster_id)
        if key in self.labeled_cluster_ids:
            self.labeled_cluster_ids = [
                k for k in self.labeled_cluster_ids if k != key
            ]
        else:
            self.labeled_cluster_ids = [*self.labeled_cluster_ids, key]
        pinned = set(self.labeled_cluster_ids)
        self.cluster_rows = [
            {
                "id": int(row["id"]),
                "label": str(row["label"]),
                "color": str(row["color"]),
                "has_label": str(row["id"]) in pinned,
                "has_override": bool(row["has_override"]),
            }
            for row in self.cluster_rows
        ]
        self._apply_cluster_label_visibility()

    @rx.event
    def clear_cluster_labels(self):
        """Hide all on-plot C-labels."""
        self.labeled_cluster_ids = []
        self.cluster_rows = [
            {
                "id": int(row["id"]),
                "label": str(row["label"]),
                "color": str(row["color"]),
                "has_label": False,
                "has_override": bool(row["has_override"]),
            }
            for row in self.cluster_rows
        ]
        self._apply_cluster_label_visibility()

    @rx.event
    async def open_cluster_color_picker(self, cluster_id: int):
        """Docked palette for one cluster (C-label click or cluster row)."""
        from dss_clustering.states.plot_state import PlotState

        key = str(cluster_id)
        color = self.cluster_color.get(key) or FALLBACK_COLOR
        row = next(
            (r for r in self.cluster_rows if int(r["id"]) == int(cluster_id)),
            None,
        )
        if row is not None:
            color = str(row["color"])
        self.cluster_color_target_id = int(cluster_id)
        self.cluster_color_target_color = str(color)
        self.cluster_color_picker_open = True
        plot = await self.get_state(PlotState)
        plot.color_picker_open = False

    @rx.event
    def close_cluster_color_picker(self):
        self.cluster_color_picker_open = False

    @rx.event
    async def set_cluster_color(self, cluster_id: int, color: str):
        key = str(cluster_id)
        self.cluster_color_override = {
            **self.cluster_color_override,
            key: color,
        }
        self.cluster_color_target_color = color
        return DendrogramState.apply_cluster_colors

    @rx.event
    async def clear_cluster_color(self, cluster_id: int):
        key = str(cluster_id)
        overrides = dict(self.cluster_color_override)
        overrides.pop(key, None)
        self.cluster_color_override = overrides
        return DendrogramState.apply_cluster_colors

    @rx.event
    async def apply_cluster_colors(self):
        """Apply cluster color overrides and refresh 3D color-by-cluster."""
        if not self.has_tree:
            return
        drawn = await self._redraw()
        if not drawn:
            return
        from dss_clustering.states.plot_state import PlotState

        yield self._purge_plotly_clabel_script()
        yield PlotState.refresh_visible_plots

    @rx.event
    async def on_leaf_click(self, event_data):
        """Cluster C-label → cluster palette; leaf → book pick or color picker."""
        from dss_clustering.pipeline.clicks import (
            extract_clicked_curve_number,
            extract_clicked_document_id,
            extract_clicked_point_number,
        )
        from dss_clustering.states.manual_cluster_state import ManualClusterState
        from dss_clustering.states.plot_state import PlotState

        curve_number = extract_clicked_curve_number(event_data)
        # Leaf markers carry [doc_id, cluster_id] — C-labels are HTML overlays.
        from dss_clustering.pipeline.clicks import extract_clicked_point

        point = extract_clicked_point(event_data)
        custom = point.get("customdata") if point else None
        is_leaf_pair = isinstance(custom, (list, tuple)) and len(custom) >= 2
        on_leaf_curve = (
            curve_number is None or curve_number == self.leaf_trace_index
        )
        doc_id = None
        if on_leaf_curve and is_leaf_pair:
            doc_id = extract_clicked_document_id(event_data)
        if doc_id is None and curve_number == self.leaf_trace_index:
            point_number = extract_clicked_point_number(event_data)
            if (
                point_number is not None
                and 0 <= point_number < len(self.leaf_document_ids)
            ):
                doc_id = self.leaf_document_ids[point_number]
        if doc_id is None:
            return
        self.cluster_color_picker_open = False
        manual = await self.get_state(ManualClusterState)
        if manual.picking:
            return ManualClusterState.toggle_document(doc_id)
        return PlotState.open_color_picker(doc_id)

    @rx.event
    def export_image(self, fmt: str):
        """Download the on-screen tree as PNG/PDF with the legend baked in."""
        from dss_clustering.export.plotly_client import export_plot_script
        from dss_clustering.states.plot_state import plot_root_id

        return rx.call_script(
            export_plot_script(
                plot_root_id("dendrogram"),
                fmt,
                "dendrogram",
                legend_export_payload(self.legend_sections),
            )
        )

    @rx.event
    async def recolor(self):
        """Apply cut height via fcluster and redraw — does not refit Z."""
        busy = await self.get_state(BusyState)
        busy.begin("Recomputing clusters…")
        yield

        try:
            drawn = await self._redraw()
        except Exception:
            busy.end()
            raise
        if not drawn:
            busy.end()
            return

        from dss_clustering.states.plot_state import PlotState
        from dss_clustering.states.table_state import TableState

        yield self._purge_plotly_clabel_script()
        yield PlotState.refresh_visible_plots
        yield TableState.recompute
        yield BusyState.release

    @rx.event
    async def refresh_colors(self):
        """A book's identity color changed on the 3D plot — redraw the leaves.

        Skips the plot recompute: the caller already redraws the 3D plot.
        """
        if not self.has_tree:
            return
        if await self._redraw():
            yield self._purge_plotly_clabel_script()

    async def _redraw(self) -> bool:
        """Cut, color and draw the tree from the stored linkage. True on success."""
        data = await self.get_state(DataState)
        token = self._token()
        bundle = get_dendrogram(token)
        if bundle is None:
            self.has_tree = False
            self.figure = Figure()
            self.status_message = "No dendrogram tree — run SVD / refit."
            return False

        Z = bundle.Z
        doc_ids = list(bundle.document_ids)
        # Display ids 1…k follow leaf order (leftmost = C1), not SciPy merge ids.
        cluster_ids = renumber_clusters_by_leaf_order(
            Z, cut_clusters(Z, self.cut_height)
        )
        unique = sorted({int(c) for c in cluster_ids})
        self._prune_cluster_customizations(unique)
        self._sync_labeled_cluster_ids(unique)
        palette = cluster_palette(len(unique))
        color_by_cluster = {
            cid: self.cluster_color_override.get(str(cid), palette[i])
            for i, cid in enumerate(unique)
        }
        cluster_label_texts = {cid: f"C{cid}" for cid in unique}

        from dss_clustering.states.plot_state import COLOR_CLUSTER, PlotState

        plot = await self.get_state(PlotState)
        use_cluster = plot.color_mode == COLOR_CLUSTER
        identity_overrides = dict(data.document_color_override)
        cluster_overrides = dict(data.document_cluster_color_override)

        leaf_labels: list[str] = []
        leaf_colors: list[str] = []
        leaf_keeps_color: list[bool] = []
        leaf_corpora: list[str] = []
        for index, doc_id in enumerate(doc_ids):
            key = str(doc_id)
            short = data.document_books.get(key) or data.document_labels.get(
                key, key
            )
            leaf_labels.append(short)
            corpus = data.document_corpus.get(key, "")
            leaf_corpora.append(corpus)
            assigned = color_by_cluster.get(int(cluster_ids[index]))
            color = resolve_book_color(
                corpus_default=data.corpus_default_color.get(corpus, FALLBACK_COLOR),
                identity_override=identity_overrides.get(key),
                cluster_color=assigned,
                cluster_override=cluster_overrides.get(key),
                use_cluster=use_cluster,
            )
            leaf_colors.append(color)
            leaf_keeps_color.append(
                key in cluster_overrides if use_cluster else key in identity_overrides
            )

        try:
            self.figure = strip_cluster_label_annotations(
                make_dendrogram_figure(
                    Z,
                    document_ids=doc_ids,
                    leaf_labels=leaf_labels,
                    leaf_identity_colors=leaf_colors,
                    cluster_ids=cluster_ids,
                    cluster_colors=color_by_cluster,
                    cut_height=self.cut_height,
                    ward_artifact_document_ids=set(self.ward_artifact_document_ids),
                    leaf_keeps_artifact_color=leaf_keeps_color,
                    view_zoom=float(self.view_zoom),
                    uirevision=f"dendrogram-view-{int(self.view_revision)}",
                )
            )
            leaf_customdata = self.figure.data[-1].customdata
            self.leaf_document_ids = [
                int(row[0]) for row in leaf_customdata
            ]
            self.leaf_trace_index = len(self.figure.data) - 1
            margin = self.figure.layout.margin
            # Cache every cluster's position; Label toggles filter this list.
            self.cluster_label_anchors = cluster_label_overlays(
                Z,
                document_ids=doc_ids,
                cluster_ids=cluster_ids,
                cluster_colors=color_by_cluster,
                cut_height=self.cut_height,
                cluster_label_texts=cluster_label_texts,
                show_cluster_label_ids=set(unique),
                view_zoom=float(self.view_zoom),
                margin_l=int(margin.l or 60),
                margin_r=int(margin.r or 30),
                margin_t=int(margin.t or 56),
                margin_b=int(margin.b or 60),
            )
            self._apply_cluster_label_visibility()
            # New figure identity: remount so Plotly cannot keep old C-label SVG.
            self._bump_plot_mount()
            self.figure_min_width = f"{figure_min_width(len(doc_ids))}px"
            self.cluster_of = clusters_as_dict(doc_ids, cluster_ids)
            self.cluster_color = {
                str(cid): color for cid, color in color_by_cluster.items()
            }
            pinned = set(self.labeled_cluster_ids)
            self.cluster_rows = [
                {
                    "id": int(cid),
                    "label": f"C{cid}",
                    "color": color_by_cluster[cid],
                    "has_label": str(cid) in pinned,
                    "has_override": str(cid) in self.cluster_color_override,
                }
                for cid in unique
            ]
            if self.cluster_color_picker_open:
                key = str(self.cluster_color_target_id)
                if key in self.cluster_color:
                    self.cluster_color_target_color = self.cluster_color[key]
            self.n_clusters = len(unique)
            leaves = []
            for index, doc_id in enumerate(doc_ids):
                leaves.append(
                    {
                        "id": int(doc_id),
                        "book": leaf_labels[index],
                        "corpus": leaf_corpora[index],
                        "color": leaf_colors[index],
                        "cluster": int(cluster_ids[index]),
                        "ward_artifact": int(doc_id) in set(self.ward_artifact_document_ids),
                    }
                )
            self.legend_sections = build_legend_model(
                [
                    {
                        "tag": "A",
                        "kind": KIND_DENDROGRAM,
                        "config": {
                            "plot": {
                                "color_mode": plot.color_mode,
                                "corpus_default_color": dict(data.corpus_default_color),
                                "document_color_override": identity_overrides,
                                "document_cluster_color_override": cluster_overrides,
                            }
                        },
                        "data": {
                            "document_ids": [int(i) for i in doc_ids],
                            "leaves": leaves,
                            "clusters": {
                                str(cid): color for cid, color in color_by_cluster.items()
                            },
                        },
                    }
                ]
            )
            self.legend_rows = legend_display_rows(self.legend_sections)
            self.n_documents = len(doc_ids)
            self.has_tree = True
            artifact_note = (
                f"; {len(self.ward_artifact_document_ids)} italic Ward artifacts"
                if bundle.linkage_method == LINKAGE_WARD and self.mark_ward_artifacts
                else ""
            )
            self.status_message = (
                f"{bundle.linkage_method}/{bundle.distance_metric} dendrogram — "
                f"{self.n_clusters} clusters at cut {self.cut_height:.3f} "
                f"({self.n_documents} books{artifact_note})."
            )
            return True
        except Exception as exc:  # noqa: BLE001
            self.has_tree = False
            self.figure = Figure()
            self.legend_sections = []
            self.legend_rows = []
            self.cluster_rows = []
            self.status_message = f"Dendrogram draw failed: {exc}"
            return False

    async def snapshot_tree(self) -> tuple[dict, dict, int] | None:
        """Tree settings and the full linkage, for saving.

        Returns ``(plot_settings, data, n_books)``, or ``None`` when there is no
        tree to save.
        """
        bundle = get_dendrogram(self._token())
        if not self.has_tree or bundle is None:
            return None
        from dss_clustering.states.plot_state import COLOR_CLUSTER, PlotState

        data = await self.get_state(DataState)
        plot_state = await self.get_state(PlotState)
        use_cluster = plot_state.color_mode == COLOR_CLUSTER
        books: dict[str, dict] = {}
        for doc_id in bundle.document_ids:
            key = str(doc_id)
            corpus = data.document_corpus.get(key, "")
            assigned = None
            if key in self.cluster_of:
                assigned = self.cluster_color.get(str(self.cluster_of[key]))
            color = resolve_book_color(
                corpus_default=data.corpus_default_color.get(corpus, FALLBACK_COLOR),
                identity_override=data.document_color_override.get(key),
                cluster_color=assigned,
                cluster_override=data.document_cluster_color_override.get(key),
                use_cluster=use_cluster,
            )
            books[key] = {
                "short": data.document_books.get(key)
                or data.document_labels.get(key, key),
                "label": data.document_labels.get(key, key),
                "corpus": corpus,
                "color": color,
            }
        tree = build_tree_data(
            Z=bundle.Z,
            doc_ids=list(bundle.document_ids),
            leaf_order=list(self.leaf_document_ids),
            books=books,
            cluster_of=dict(self.cluster_of),
            cluster_color=dict(self.cluster_color),
            ward_artifact_ids=list(self.ward_artifact_document_ids),
            cut_height=self.cut_height,
            linkage_method=bundle.linkage_method,
            distance_metric=bundle.distance_metric,
        )
        plot = {
            "linkage_method": self.linkage_method,
            "distance_metric": self.distance_metric,
            "cut_height": float(self.cut_height),
            "mark_ward_artifacts": bool(self.mark_ward_artifacts),
            "ward_artifact_document_ids": list(self.ward_artifact_document_ids),
            "n_clusters": int(self.n_clusters),
            "color_mode": plot_state.color_mode,
            "corpus_default_color": dict(data.corpus_default_color),
            "document_color_override": dict(data.document_color_override),
            "document_cluster_color_override": dict(
                data.document_cluster_color_override
            ),
            # Live UI is pins-only; "hidden" means use labeled_cluster_ids as shown set.
            "cluster_label_mode": CLUSTER_LABEL_HIDDEN,
            "labeled_cluster_ids": list(self.labeled_cluster_ids),
            "cluster_color_override": dict(self.cluster_color_override),
        }
        return plot, tree, len(tree["document_ids"])
