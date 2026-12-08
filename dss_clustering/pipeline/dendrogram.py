"""Hierarchical clustering dendrogram (spec §8.7).

SciPy computes the tree; Plotly draws it so leaves can later receive clicks
(Phase 3). Cut-height reclustering uses ``fcluster`` without refitting ``Z``.
"""

from __future__ import annotations

from html import escape

import numpy as np
import plotly.graph_objects as go
from scipy.cluster.hierarchy import dendrogram, fcluster, linkage

from dss_clustering.colors import CLUSTER_PALETTE

LINKAGE_WARD = "ward"
LINKAGE_AVERAGE = "average"
METRIC_EUCLIDEAN = "euclidean"
METRIC_COSINE = "cosine"

# Links above the cut (joining clusters) stay light gray so the cut reads clearly.
MIXED_LINK_COLOR = "#9ca3af"
CLUSTER_LABEL_FONT_SIZE = 24

DEFAULT_LABEL_FONT_SIZE = 13
# Horizontal room each leaf needs so rotated labels do not collide.
PX_PER_LEAF = 15
# Live view zoom (1 = full tree); button zoom clamps to this range.
VIEW_ZOOM_MIN = 0.25
VIEW_ZOOM_MAX = 4.0


def figure_min_width(n_leaves: int) -> int:
    """Width the tree needs for legible leaf labels; container scrolls past it."""
    return max(320, n_leaves * PX_PER_LEAF + 80)


def _shade(hex_color: str, factor: float) -> str:
    """Lighten (factor > 1) or darken (factor < 1) a #rrggbb color."""
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    scaled = (min(255, max(0, int(round(channel * factor)))) for channel in (r, g, b))
    return "#" + "".join(f"{channel:02X}" for channel in scaled)


def cluster_palette(n: int) -> list[str]:
    """Stable palette for cluster ids 1..n, kept distinguishable side by side.

    Cuts often produce more clusters than the base palette has entries, so
    additional passes reuse the hues at a different brightness rather than
    repeating an identical color.
    """
    if n <= 0:
        return []
    base = CLUSTER_PALETTE
    # Darker then lighter, so a reused hue still reads as a different cluster.
    shades = (1.0, 0.62, 1.38, 0.8, 1.18)
    colors: list[str] = []
    for i in range(n):
        hue = base[i % len(base)]
        factor = shades[(i // len(base)) % len(shades)]
        colors.append(hue if factor == 1.0 else _shade(hue, factor))
    return colors


def fit_linkage(
    embedding: np.ndarray,
    *,
    method: str,
    metric: str,
) -> np.ndarray:
    """Fit hierarchical clustering on the analysis-space embedding."""
    if embedding.ndim != 2 or embedding.shape[0] < 2:
        raise ValueError("Need at least 2 books for a dendrogram.")
    method = method if method in (LINKAGE_WARD, LINKAGE_AVERAGE) else LINKAGE_WARD
    if method == LINKAGE_WARD:
        metric = METRIC_EUCLIDEAN
    elif metric not in (METRIC_EUCLIDEAN, METRIC_COSINE):
        metric = METRIC_EUCLIDEAN
    return linkage(
        embedding,
        method=method,
        metric=metric,
        optimal_ordering=True,
    )


def cut_clusters(Z: np.ndarray, cut_height: float) -> np.ndarray:
    """Assign each observation a cluster id at the given distance cut."""
    if Z.size == 0:
        return np.array([], dtype=int)
    t = float(cut_height)
    max_h = float(Z[:, 2].max()) if Z.shape[0] else 0.0
    if max_h <= 0:
        return np.ones(Z.shape[0] + 1, dtype=int)
    t = min(max(t, 0.0), max_h)
    # Cutting at (or above) the root merge yields one cluster; nudge slightly down.
    if t >= max_h:
        t = max_h * (1.0 - 1e-9) if max_h > 0 else 0.0
    return fcluster(Z, t=t, criterion="distance")


def renumber_clusters_by_leaf_order(
    Z: np.ndarray,
    raw_ids: np.ndarray,
) -> np.ndarray:
    """Remap SciPy cluster ids so 1 = leftmost on the dendrogram, then 2, 3, …

    ``fcluster`` ids follow the merge tree, not leaf display order. Relabeling
    by first leaf position keeps C-labels and the palette aligned left-to-right.
    """
    labels = np.asarray(raw_ids, dtype=int)
    if labels.size == 0 or Z.size == 0:
        return labels.copy()
    leaves = list(dendrogram(Z, no_plot=True)["leaves"])
    first_pos: dict[int, int] = {}
    for pos, obs in enumerate(leaves):
        if obs < 0 or obs >= labels.size:
            continue
        cid = int(labels[obs])
        if cid not in first_pos:
            first_pos[cid] = pos
    ordered = sorted(first_pos, key=first_pos.get)
    remap = {old: new for new, old in enumerate(ordered, start=1)}
    return np.array([remap[int(c)] for c in labels], dtype=int)


def default_cut_height(Z: np.ndarray) -> float:
    """Match the original scripts' default cut between merges 8 and 9."""
    if Z.size == 0:
        return 0.0
    if Z.shape[0] >= 9:
        return float((Z[-8, 2] + Z[-9, 2]) / 2.0)
    # Small interactive selections do not have nine merges.
    return float(Z[:, 2].max()) * 0.7


def max_cut_height(Z: np.ndarray) -> float:
    if Z.size == 0:
        return 1.0
    return float(max(Z[:, 2].max(), 1e-9))


def make_dendrogram_figure(
    Z: np.ndarray,
    *,
    document_ids: list[int],
    leaf_labels: list[str],
    leaf_identity_colors: list[str],
    cluster_ids: np.ndarray,
    cluster_colors: dict[int, str],
    cut_height: float,
    ward_artifact_document_ids: set[int] | None = None,
    leaf_keeps_artifact_color: list[bool] | None = None,
    label_font_size: int = DEFAULT_LABEL_FONT_SIZE,
    cluster_label_texts: dict[int, str] | None = None,
    show_cluster_label_ids: set[int] | None = None,
    embed_cluster_labels: bool = False,
    view_zoom: float = 1.0,
    uirevision: str = "dendrogram-view",
) -> go.Figure:
    """Draw SciPy dendrogram geometry as Plotly traces (spec §8.7).

    Live UI draws C-labels as an HTML overlay (see ``cluster_label_overlays``)
    so Short/Hide does not fight Plotly.react. Pass ``embed_cluster_labels=True``
    for static/saved figures that need annotations baked into the figure.
    """
    n = len(document_ids)
    if n < 2 or Z.shape[0] != n - 1:
        raise ValueError("Linkage matrix does not match document count.")

    labels = [str(x) for x in leaf_labels]
    R = dendrogram(Z, no_plot=True, labels=labels)
    leaves: list[int] = list(R["leaves"])
    obs_to_x = {obs: 5.0 + 10.0 * pos for pos, obs in enumerate(leaves)}

    traces: list = []
    x_max = 10.0 * n
    traces.append(
        go.Scatter(
            x=[0, x_max],
            y=[cut_height, cut_height],
            mode="lines",
            line={"color": "#f59e0b", "width": 2, "dash": "dash"},
            hoverinfo="skip",
            showlegend=False,
            name="cut",
        )
    )

    # Tallest below-cut U-link per cluster — anchor for C1/C2 labels.
    cluster_top_y: dict[int, float] = {}
    cut = float(cut_height)
    for xs, ys in zip(R["icoord"], R["dcoord"]):
        # Anything that reaches above the cut is the joining scaffold.
        if float(max(ys)) > cut + 1e-9:
            color = MIXED_LINK_COLOR
        else:
            x0, x1 = min(xs), max(xs)
            spanned = [
                obs
                for obs, xpos in obs_to_x.items()
                if x0 - 1e-6 <= xpos <= x1 + 1e-6
            ]
            if not spanned:
                color = MIXED_LINK_COLOR
            else:
                ids = {int(cluster_ids[o]) for o in spanned}
                if len(ids) == 1:
                    cid = next(iter(ids))
                    color = cluster_colors.get(cid, MIXED_LINK_COLOR)
                    cluster_top_y[cid] = max(
                        cluster_top_y.get(cid, 0.0), float(max(ys))
                    )
                else:
                    color = MIXED_LINK_COLOR
        traces.append(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines",
                line={"color": color, "width": 2},
                hoverinfo="skip",
                showlegend=False,
            )
        )

    max_h = max_cut_height(Z)
    label_y_offset = max(0.04 * max_h, 0.02)
    fallback_y = max(cut * 0.5, 1e-6)
    # Reserve headroom for HTML C-labels even when Hide is on (stable layout).
    all_cids = sorted({int(c) for c in cluster_ids})
    label_ys: list[float] = [
        cluster_top_y.get(cid, fallback_y) + label_y_offset for cid in all_cids
    ]

    leaf_x = [obs_to_x[i] for i in leaves]
    leaf_y = [0.0] * n
    leaf_text = [labels[i] for i in leaves]
    leaf_colors = [leaf_identity_colors[i] for i in leaves]
    leaf_docs = [document_ids[i] for i in leaves]
    leaf_clusters = [int(cluster_ids[i]) for i in leaves]
    artifact_ids = ward_artifact_document_ids or set()
    leaf_is_artifact = [doc_id in artifact_ids for doc_id in leaf_docs]
    keep_flags = leaf_keeps_artifact_color or [False] * n
    leaf_keeps_color = [bool(keep_flags[i]) for i in leaves]

    traces.append(
        go.Scatter(
            x=leaf_x,
            y=leaf_y,
            mode="markers",
            text=leaf_text,
            marker={
                "size": 10,
                "color": leaf_colors,
                "line": {"width": 1, "color": "#222"},
            },
            customdata=[[int(d), int(c)] for d, c in zip(leaf_docs, leaf_clusters)],
            hovertemplate=(
                "<b>%{text}</b><br>cluster=%{customdata[1]}<extra></extra>"
            ),
            showlegend=False,
            name="leaves",
        )
    )

    # Rotated per-leaf annotations: Scatter text cannot be angled, and tick
    # labels cannot carry a per-book identity color.
    annotations = []
    for x, text, color, is_artifact, keeps_color in zip(
        leaf_x, leaf_text, leaf_colors, leaf_is_artifact, leaf_keeps_color
    ):
        # Every leaf is HTML with an inline color. Plain text lets Plotly
        # drop the name on a linkage switch and draw the gray x position
        # instead, and font.color is ignored once any leaf uses HTML.
        gray_artifact = is_artifact and not keeps_color
        shown = "#808080" if gray_artifact else color
        safe_text = escape(text)
        body = f"<i>{safe_text}</i>" if is_artifact else safe_text
        label = f'<span style="color:{escape(shown, quote=True)}">{body}</span>'
        annotations.append(
            {
            "x": x,
            "y": 0.0,
            "text": label,
            "showarrow": False,
            "textangle": -90,
            "xanchor": "center",
            "yanchor": "top",
            "yshift": -10,
            "font": {
                "size": max(9, label_font_size - 2) if gray_artifact else label_font_size,
                "color": shown,
            },
        }
        )

    if embed_cluster_labels:
        show_cids = {
            int(cid)
            for cid in (
                show_cluster_label_ids
                if show_cluster_label_ids is not None
                else set()
            )
        }
        for row in cluster_label_overlays(
            Z,
            document_ids=document_ids,
            cluster_ids=cluster_ids,
            cluster_colors=cluster_colors,
            cut_height=cut,
            cluster_label_texts=cluster_label_texts,
            show_cluster_label_ids=show_cids,
            view_zoom=view_zoom,
            label_font_size=label_font_size,
        ):
            annotations.append(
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
            )

    longest = max((len(t) for t in leaf_text), default=0)
    bottom_margin = min(280, 60 + int(longest * label_font_size * 0.62))
    y_top = max_h * 1.12
    if label_ys:
        y_top = max(y_top, max(label_ys) * 1.12)
    # Stable top margin so Hide does not reflow the Plotly canvas.
    top_margin = 56 if all_cids else 30

    zoom = float(view_zoom) if view_zoom else 1.0
    zoom = max(VIEW_ZOOM_MIN, min(VIEW_ZOOM_MAX, zoom))
    x_mid = x_max / 2.0
    y_mid = y_top / 2.0
    x_half = (x_max / 2.0) / zoom
    y_half = (y_top / 2.0) / zoom
    x_range = [x_mid - x_half, x_mid + x_half]
    y_range = [max(0.0, y_mid - y_half), y_mid + y_half]

    fig = go.Figure(data=traces)
    fig.update_layout(
        margin={"l": 60, "r": 30, "t": top_margin, "b": bottom_margin},
        height=520 + bottom_margin + max(0, top_margin - 30),
        annotations=annotations,
        uirevision=uirevision,
        xaxis={
            "showticklabels": False,
            "showgrid": False,
            "zeroline": False,
            "range": x_range,
            "fixedrange": False,
            "uirevision": uirevision,
        },
        yaxis={
            "title": {"text": "Distance", "font": {"size": 14}},
            "showgrid": True,
            "gridcolor": "#333",
            "zeroline": False,
            "range": y_range,
            "fixedrange": False,
            "uirevision": uirevision,
            "tickfont": {"size": 12},
        },
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": "#c8c8c8"},
        showlegend=False,
        autosize=True,
        clickmode="event",
    )
    return fig


def cluster_label_overlays(
    Z: np.ndarray,
    *,
    document_ids: list[int],
    cluster_ids: np.ndarray,
    cluster_colors: dict[int, str],
    cut_height: float,
    cluster_label_texts: dict[int, str] | None = None,
    show_cluster_label_ids: set[int] | None = None,
    view_zoom: float = 1.0,
    label_font_size: int = DEFAULT_LABEL_FONT_SIZE,
    margin_l: int = 60,
    margin_r: int = 30,
    margin_t: int = 56,
    margin_b: int = 60,
) -> list[dict]:
    """HTML/export C-label rows for currently visible cluster ids.

    Positions are data coords plus CSS ``left`` / ``bottom`` calc() strings that
    map into the Plotly plot area (pass the figure's real margins).
    """
    n = len(document_ids)
    if n < 2 or Z.shape[0] != n - 1:
        return []

    show_cids = {
        int(cid)
        for cid in (
            show_cluster_label_ids
            if show_cluster_label_ids is not None
            else set()
        )
    }
    if not show_cids:
        return []

    R = dendrogram(Z, no_plot=True)
    leaves: list[int] = list(R["leaves"])
    obs_to_x = {obs: 5.0 + 10.0 * pos for pos, obs in enumerate(leaves)}
    cut = float(cut_height)
    cluster_top_y: dict[int, float] = {}
    for xs, ys in zip(R["icoord"], R["dcoord"]):
        if float(max(ys)) > cut + 1e-9:
            continue
        x0, x1 = min(xs), max(xs)
        spanned = [
            obs
            for obs, xpos in obs_to_x.items()
            if x0 - 1e-6 <= xpos <= x1 + 1e-6
        ]
        if not spanned:
            continue
        ids = {int(cluster_ids[o]) for o in spanned}
        if len(ids) != 1:
            continue
        cid = next(iter(ids))
        cluster_top_y[cid] = max(cluster_top_y.get(cid, 0.0), float(max(ys)))

    max_h = max_cut_height(Z)
    label_y_offset = max(0.04 * max_h, 0.02)
    fallback_y = max(cut * 0.5, 1e-6)
    font_size = max(CLUSTER_LABEL_FONT_SIZE, label_font_size + 11)
    texts_map = {int(k): str(v) for k, v in (cluster_label_texts or {}).items()}

    all_cids = sorted({int(c) for c in cluster_ids})
    label_ys = [
        cluster_top_y.get(cid, fallback_y) + label_y_offset for cid in all_cids
    ]
    x_max = 10.0 * n
    y_top = max_h * 1.12
    if label_ys:
        y_top = max(y_top, max(label_ys) * 1.12)
    zoom = float(view_zoom) if view_zoom else 1.0
    zoom = max(VIEW_ZOOM_MIN, min(VIEW_ZOOM_MAX, zoom))
    x_mid = x_max / 2.0
    y_mid = y_top / 2.0
    x_range = [x_mid - (x_max / 2.0) / zoom, x_mid + (x_max / 2.0) / zoom]
    y_range = [max(0.0, y_mid - (y_top / 2.0) / zoom), y_mid + (y_top / 2.0) / zoom]
    x_span = max(x_range[1] - x_range[0], 1e-9)
    y_span = max(y_range[1] - y_range[0], 1e-9)

    # One shared height — in line with the tallest cluster crown.
    shared_y = max(label_ys) if label_ys else (fallback_y + label_y_offset)
    y_frac = (shared_y - y_range[0]) / y_span
    rows: list[dict] = []
    for cid in all_cids:
        if cid not in show_cids:
            continue
        leaf_xs = [
            obs_to_x[obs]
            for obs in leaves
            if int(cluster_ids[obs]) == cid and obs in obs_to_x
        ]
        if not leaf_xs:
            continue
        x = (min(leaf_xs) + max(leaf_xs)) / 2.0
        x_frac = (x - x_range[0]) / x_span
        if x_frac < -0.05 or x_frac > 1.05 or y_frac < -0.05 or y_frac > 1.05:
            continue
        color = cluster_colors.get(cid, MIXED_LINK_COLOR)
        rows.append(
            {
                "id": int(cid),
                "text": texts_map.get(cid, f"C{cid}"),
                "color": color,
                "x": float(x),
                "y": float(shared_y),
                "font_size": int(font_size),
                "left": (
                    f"calc({int(margin_l)}px + {x_frac:.5f} * "
                    f"(100% - {int(margin_l) + int(margin_r)}px))"
                ),
                "bottom": (
                    f"calc({int(margin_b)}px + {y_frac:.5f} * "
                    f"(100% - {int(margin_t) + int(margin_b)}px))"
                ),
            }
        )
    return rows


def is_plain_cluster_label_text(text: object) -> bool:
    """True for baked C1/C2 annotation text (not HTML leaf names)."""
    if not isinstance(text, str) or "<" in text:
        return False
    return len(text) >= 2 and text[0] == "C" and text[1:].isdigit()


def strip_cluster_label_annotations(fig: go.Figure) -> go.Figure:
    """Remove stale plain C-label annotations left by older figure builds."""
    anns = fig.layout.annotations or ()
    kept = [a for a in anns if not is_plain_cluster_label_text(getattr(a, "text", None))]
    if len(kept) != len(anns):
        fig.update_layout(annotations=kept)
    return fig


def clusters_as_dict(
    document_ids: list[int],
    cluster_ids: np.ndarray,
) -> dict[str, int]:
    """JSON-friendly document_id → cluster_id map."""
    return {str(doc_id): int(cid) for doc_id, cid in zip(document_ids, cluster_ids)}
