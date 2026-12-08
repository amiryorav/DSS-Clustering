"""JSON-ready snapshots of a plot, for saving to the local SQLite database.

Pure functions only: callers pass in plain values read from the app state, so
the shape of a saved plot can be tested without running the app. Every value is
converted to a plain ``int`` / ``float`` / ``str`` so it stores as JSON.
"""

from __future__ import annotations

import math

SCHEMA_VERSION = 1

KIND_3D = "3d"
KIND_DENDROGRAM = "dendrogram"


def _float_rows(matrix) -> list[list[float]]:
    return [[float(v) for v in row] for row in matrix]


def build_config(kind: str, analysis: dict, plot: dict) -> dict:
    """Configuration that produced a plot: the pipeline plus the plot settings."""
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": kind,
        "analysis": dict(analysis),
        "plot": dict(plot),
    }


def build_3d_data(
    *,
    coords,
    doc_ids: list[int],
    book_rows: list[dict],
    cluster_of: dict,
    all_labels: bool,
    axis_titles,
    method_note: str,
) -> dict:
    """Every book as one entry, hidden books included, with x / y / z."""
    by_id = {int(row["id"]): row for row in book_rows}
    points: list[dict] = []
    for i, doc_id in enumerate(doc_ids):
        doc_id = int(doc_id)
        row = by_id.get(doc_id, {})
        key = str(doc_id)
        cluster = cluster_of.get(key)
        points.append(
            {
                "id": doc_id,
                "book": row.get("short", key),
                "label": row.get("label", key),
                "corpus": row.get("corpus", ""),
                "x": float(coords[i][0]),
                "y": float(coords[i][1]),
                "z": float(coords[i][2]) if len(coords[i]) > 2 else 0.0,
                "color": row.get("color", ""),
                "cluster": int(cluster) if cluster is not None else None,
                "visible": bool(row.get("visible", True)),
                "label_shown": bool(all_labels or row.get("has_label", False)),
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "axis_titles": [str(t) for t in axis_titles],
        "method_note": str(method_note or ""),
        "points": points,
    }


def build_tree_data(
    *,
    Z,
    doc_ids: list[int],
    leaf_order: list[int],
    books: dict[str, dict],
    cluster_of: dict,
    cluster_color: dict,
    ward_artifact_ids: set[int] | list[int],
    cut_height: float,
    linkage_method: str,
    distance_metric: str,
) -> dict:
    """The full linkage matrix, leaf order and the colored cut."""
    artifacts = {int(i) for i in ward_artifact_ids}
    leaves: list[dict] = []
    for doc_id in doc_ids:
        doc_id = int(doc_id)
        key = str(doc_id)
        info = books.get(key, {})
        cluster = cluster_of.get(key)
        leaves.append(
            {
                "id": doc_id,
                "book": info.get("short", key),
                "label": info.get("label", key),
                "corpus": info.get("corpus", ""),
                "color": info.get("color", ""),
                "cluster": int(cluster) if cluster is not None else None,
                "ward_artifact": doc_id in artifacts,
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "linkage_method": str(linkage_method),
        "distance_metric": str(distance_metric),
        "cut_height": float(cut_height),
        "document_ids": [int(i) for i in doc_ids],
        "linkage": _float_rows(Z),
        "leaf_order": [int(i) for i in leaf_order],
        "leaves": leaves,
        "clusters": {str(k): str(v) for k, v in cluster_color.items()},
    }


# Accepted values, mirroring the plot state's modes.
_METHODS = ("svd", "umap", "tsne")
_COLOR_MODES = ("identity", "cluster")
_LABEL_MODES = ("short", "hidden")
_MORPHOLOGY = "morphology"


def camera_to_angles(camera: dict | None) -> tuple[float, float, float] | None:
    """Turn a saved Plotly camera eye into ``(azimuth, elevation, distance)``.

    The plot's camera pads work in degrees and distance, so a saved eye vector
    is converted back. Returns None when the camera is missing or unusable.
    """
    try:
        eye = (camera or {})["eye"]
        x, y, z = float(eye["x"]), float(eye["y"]), float(eye["z"])
    except (KeyError, TypeError, ValueError):
        return None
    distance = math.sqrt(x * x + y * y + z * z)
    if distance <= 0:
        return None
    return (
        math.degrees(math.atan2(y, x)),
        math.degrees(math.asin(max(-1.0, min(1.0, z / distance)))),
        distance,
    )


def _str_ids(values, known: set[str] | None) -> list[str]:
    ids = [str(v) for v in (values or [])]
    return [i for i in ids if known is None or i in known]


def _int_or(value, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return default


def _float_or(value, default: float, minimum: float = 0.0) -> float:
    try:
        return max(minimum, float(value))
    except (TypeError, ValueError):
        return default


def restore_settings(saved: dict, known_document_ids: set[int] | None = None) -> dict:
    """Validate a saved plot into values ready to apply to the app state.

    ``saved`` is the row from ``repository.get_saved_plot``. Book ids that are no
    longer in the catalog (``known_document_ids``) are dropped and counted.
    Missing keys fall back to defaults, so plots saved by an earlier version
    still load.
    """
    config = saved.get("config") or {}
    analysis = dict(config.get("analysis") or {})
    plot = config.get("plot") or {}
    kind = saved.get("kind", "")

    known_text = (
        {str(i) for i in known_document_ids} if known_document_ids is not None else None
    )
    wanted = [int(i) for i in analysis.get("selected_document_ids", [])]
    kept = [i for i in wanted if known_document_ids is None or i in known_document_ids]
    analysis["selected_document_ids"] = kept
    excluded = analysis.get("excluded_fragments") or {}
    analysis["excluded_fragments"] = {
        str(k): list(v)
        for k, v in excluded.items()
        if known_text is None or str(k) in known_text
    }

    colors = {
        "corpus_default_color": (
            {str(k): str(v) for k, v in plot["corpus_default_color"].items()}
            if plot.get("corpus_default_color")
            else None
        ),
        "document_color_override": {
            str(k): str(v)
            for k, v in (plot.get("document_color_override") or {}).items()
            if known_text is None or str(k) in known_text
        },
        "document_cluster_color_override": {
            str(k): str(v)
            for k, v in (plot.get("document_cluster_color_override") or {}).items()
            if known_text is None or str(k) in known_text
        },
    }

    plot_settings = None
    dendrogram_settings = None
    if kind == KIND_3D:
        method = plot.get("method")
        color_mode = plot.get("color_mode")
        label_mode = plot.get("label_mode")
        plot_settings = {
            "method": method if method in _METHODS else "svd",
            "dim_x": _int_or(plot.get("dim_x"), 1),
            "dim_y": _int_or(plot.get("dim_y"), 2),
            "dim_z": _int_or(plot.get("dim_z"), 3),
            "umap_n_neighbors": _int_or(plot.get("umap_n_neighbors"), 15, 2),
            "umap_min_dist": _float_or(plot.get("umap_min_dist"), 0.1),
            "tsne_perplexity": _float_or(plot.get("tsne_perplexity"), 30.0, 5.0),
            "color_mode": color_mode if color_mode in _COLOR_MODES else "identity",
            "label_mode": label_mode if label_mode in _LABEL_MODES else "hidden",
            "labeled_document_ids": _str_ids(plot.get("labeled_document_ids"), known_text),
            "hidden_document_ids": _str_ids(plot.get("hidden_document_ids"), known_text),
            "camera_angles": camera_to_angles(plot.get("camera")),
        }
    elif kind == KIND_DENDROGRAM:
        cluster_label_mode = plot.get("cluster_label_mode")
        dendrogram_settings = {
            "color_mode": (
                plot.get("color_mode")
                if plot.get("color_mode") in _COLOR_MODES
                else "identity"
            ),
            "cluster_label_mode": (
                cluster_label_mode
                if cluster_label_mode in _LABEL_MODES
                else "short"
            ),
            "labeled_cluster_ids": [
                str(k) for k in (plot.get("labeled_cluster_ids") or [])
            ],
            "cluster_color_override": {
                str(k): str(v)
                for k, v in (plot.get("cluster_color_override") or {}).items()
            },
        }

    if "mark_ward_artifacts" in plot:
        mark = bool(plot["mark_ward_artifacts"])
    else:
        # Older saves: the flag follows the feature mode, as in FeatureState.
        mark = analysis.get("feature_mode") == _MORPHOLOGY

    return {
        "kind": kind,
        "name": saved.get("name", ""),
        "analysis": analysis,
        "dropped_books": len(wanted) - len(kept),
        "plot": plot_settings,
        "dendrogram": dendrogram_settings,
        "colors": colors,
        "mark_ward_artifacts": mark,
    }
