"""Redraw saved plots from their stored JSON, with no recompute.

The popup preview uses these. A saved plot is a snapshot: the figures are built
only from what was saved, never from the live analysis.
"""

from __future__ import annotations

import numpy as np
from plotly.graph_objects import Figure

from dss_clustering.pipeline.dendrogram import (
    figure_min_width,
    make_dendrogram_figure,
)
from dss_clustering.pipeline.plotting import make_3d_scatter

PREVIEW_3D_HEIGHT = 520


def figure_from_3d(data: dict, *, plot_id: int = 0) -> tuple[Figure, int]:
    """3D scatter of the saved points. Returns ``(figure, hidden_book_count)``.

    Hidden books are left out, as they are on the live plot.
    """
    points = list(data.get("points", []))
    shown = [p for p in points if p.get("visible", True)]
    hidden = len(points) - len(shown)
    if not shown:
        raise ValueError("All books in this saved plot were hidden.")
    titles = list(data.get("axis_titles") or ["X", "Y", "Z"])
    titles = (titles + ["Y", "Z"])[:3] if len(titles) < 3 else titles[:3]
    colors = [p.get("color") or "#888888" for p in shown]
    figure = make_3d_scatter(
        [float(p["x"]) for p in shown],
        [float(p["y"]) for p in shown],
        [float(p["z"]) for p in shown],
        labels=[p["book"] if p.get("label_shown") else "" for p in shown],
        hover_labels=[p.get("label") or p.get("book", "") for p in shown],
        colors=colors,
        document_ids=[int(p["id"]) for p in shown],
        axis_titles=(titles[0], titles[1], titles[2]),
        show_labels=False,
        label_colors=colors,
        height=PREVIEW_3D_HEIGHT,
        uirevision=f"saved-plot-{plot_id}",
    )
    return figure, hidden


def figure_from_tree(data: dict, config: dict) -> tuple[Figure, int]:
    """Dendrogram from the saved linkage. Returns ``(figure, min_width_px)``."""
    doc_ids = [int(i) for i in data.get("document_ids", [])]
    Z = np.array(data.get("linkage", []), dtype=float)
    if len(doc_ids) < 2 or Z.ndim != 2 or Z.shape[0] != len(doc_ids) - 1:
        raise ValueError("The saved linkage matrix does not match its books.")
    leaves = {int(leaf["id"]): leaf for leaf in data.get("leaves", [])}
    overrides = (config.get("plot") or {}).get("document_color_override") or {}
    labels: list[str] = []
    colors: list[str] = []
    cluster_ids: list[int] = []
    keeps_color: list[bool] = []
    for doc_id in doc_ids:
        leaf = leaves.get(doc_id, {})
        labels.append(leaf.get("book", str(doc_id)))
        colors.append(leaf.get("color") or "#888888")
        cluster_ids.append(int(leaf.get("cluster") or 1))
        keeps_color.append(str(doc_id) in overrides)
    cluster_colors = {int(k): v for k, v in (data.get("clusters") or {}).items()}
    plot_cfg = config.get("plot") or {}
    label_mode = plot_cfg.get("cluster_label_mode", "hidden")
    pinned = {int(k) for k in (plot_cfg.get("labeled_cluster_ids") or []) if str(k).isdigit()}
    all_cids = set(cluster_colors)
    # short + empty pins (legacy) → all labels; otherwise only pinned/visible ids.
    if label_mode == "short" and not pinned:
        show_cids = all_cids
    else:
        show_cids = {cid for cid in all_cids if cid in pinned}
    # Saved effective colors already include overrides; re-apply override map
    # when present so older saves that only stored the merged clusters still work.
    overrides = {
        int(k): v for k, v in (plot_cfg.get("cluster_color_override") or {}).items()
    }
    for cid, color in overrides.items():
        cluster_colors[cid] = color
    figure = make_dendrogram_figure(
        Z,
        document_ids=doc_ids,
        leaf_labels=labels,
        leaf_identity_colors=colors,
        cluster_ids=np.array(cluster_ids, dtype=int),
        cluster_colors=cluster_colors,
        cut_height=float(data.get("cut_height", 0.0)),
        ward_artifact_document_ids={
            int(i) for i, leaf in leaves.items() if leaf.get("ward_artifact")
        },
        leaf_keeps_artifact_color=keeps_color,
        cluster_label_texts={cid: f"C{cid}" for cid in all_cids},
        show_cluster_label_ids=show_cids,
        embed_cluster_labels=True,
    )
    return figure, figure_min_width(len(doc_ids))


def describe_saved_plot(kind: str, config: dict, data: dict) -> list[str]:
    """A few short lines about how the saved plot was made, for the popup."""
    analysis = config.get("analysis") or {}
    plot = config.get("plot") or {}
    lines: list[str] = []
    if kind == "3d":
        points = data.get("points", [])
        hidden = sum(1 for p in points if not p.get("visible", True))
        lines.append(
            f"{len(points)} books" + (f", {hidden} hidden" if hidden else "")
        )
        method = str(plot.get("method", "")).upper()
        if method:
            lines.append(f"Method: {method}")
        if data.get("method_note"):
            lines.append(str(data["method_note"]))
        if plot.get("color_mode"):
            lines.append(f"Colors: {plot['color_mode']}")
    else:
        lines.append(f"{len(data.get('document_ids', []))} books")
        lines.append(
            f"{data.get('linkage_method', '')} linkage, "
            f"{data.get('distance_metric', '')} distance"
        )
        lines.append(
            f"Cut height {float(data.get('cut_height', 0.0)):.3f}, "
            f"{len(data.get('clusters', {}))} clusters"
        )
    if analysis.get("feature_mode"):
        lines.append(f"Features: {analysis['feature_mode']}")
    if analysis.get("rescale_mode"):
        lines.append(f"Rescaling: {analysis['rescale_mode']}")
    return [line for line in lines if line.strip()]
