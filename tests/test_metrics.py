"""Smoke tests for metrics helpers used by tables / manual cluster."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import dendrogram, linkage

from dss_clustering.colors import CLUSTER_PALETTE
from dss_clustering.pipeline.dendrogram import (
    cluster_label_overlays,
    cluster_palette,
    cut_clusters,
    fit_linkage,
    make_dendrogram_figure,
    renumber_clusters_by_leaf_order,
)
from dss_clustering.pipeline.metrics import (
    CORPUS_ALL,
    SCOPE_BOOK,
    SCOPE_CLUSTER,
    SCOPE_CORPUS,
    SCOPE_MANUAL,
    build_phase_rows,
    common_features,
    corpus_wide_stability,
    diff_features,
    nearest_group_by_centroid,
    resolve_side,
    shared_features,
    ward_artifact_document_ids,
    ward_merge_height,
)

SELECTED = [1, 2, 3, 4]
DOCUMENT_CORPUS = {1: "mikra", 2: "mikra", 3: "mishna", 4: "dss"}
CLUSTER_OF = {1: 1, 2: 1, 3: 2, 4: 2}
MANUAL_GROUPS = {"7": [2, 4, 99]}


def _resolve(kind: str, value: str) -> list[int]:
    return resolve_side(
        kind,
        value,
        selected_document_ids=SELECTED,
        document_corpus=DOCUMENT_CORPUS,
        cluster_of=CLUSTER_OF,
        manual_groups=MANUAL_GROUPS,
    )


def test_resolve_side_covers_every_group_kind():
    assert _resolve(SCOPE_CORPUS, CORPUS_ALL) == SELECTED
    assert _resolve(SCOPE_CORPUS, "mikra") == [1, 2]
    assert _resolve(SCOPE_CLUSTER, "2") == [3, 4]
    assert _resolve(SCOPE_BOOK, "3") == [3]
    # Manual groups are filtered down to the current selection (99 is dropped).
    assert _resolve(SCOPE_MANUAL, "7") == [2, 4]


def test_resolve_side_returns_empty_for_unknown_values():
    assert _resolve(SCOPE_MANUAL, "does-not-exist") == []
    assert _resolve(SCOPE_CLUSTER, "not-a-number") == []
    assert _resolve(SCOPE_BOOK, "999") == []


def test_shared_and_diff_features():
    frame = pd.DataFrame(
        {
            "a": [10.0, 9.0, 1.0, 0.0],
            "b": [0.0, 1.0, 8.0, 9.0],
            "c": [5.0, 5.0, 5.0, 5.0],
        },
        index=[1, 2, 3, 4],
    )
    top = shared_features(frame, [1, 2], n=2)
    assert list(top.index)[0] == "a"
    distinctive, gap = diff_features(frame, [1, 2], [3, 4], n=2)
    assert "a" in distinctive.index
    assert "b" in gap.index


def test_common_features_keeps_intersection_ranked_by_union():
    frame = pd.DataFrame(
        {
            "only_x": [10.0, 9.0, 0.0, 0.0],
            "only_y": [0.0, 0.0, 8.0, 9.0],
            "shared_high": [6.0, 6.0, 6.0, 6.0],
            "shared_low": [1.0, 1.0, 1.0, 1.0],
        },
        index=[1, 2, 3, 4],
    )
    common = common_features(frame, [1, 2], [3, 4], n=3)
    assert list(common.index) == ["shared_high", "shared_low"]
    assert "only_x" not in common.index
    assert "only_y" not in common.index


def test_common_features_empty_when_one_side_missing():
    frame = pd.DataFrame({"a": [1.0, 2.0]}, index=[1, 2])
    empty = common_features(frame, [1], [], n=2)
    assert empty.empty


def test_ward_merge_height_and_stability_shape():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(6, 4))
    Z = linkage(X, method="ward")
    ids = list(range(10, 16))
    ward = ward_merge_height(Z, ids)
    assert ward.shape == (6, 6)
    # Fake agreement distances: identical neighbor views → stability 1.0
    dist = pd.DataFrame(np.eye(6), index=ids, columns=ids)
    # Make off-diagonal increasing so neighbors are deterministic
    for i, a in enumerate(ids):
        for j, b in enumerate(ids):
            if i != j:
                dist.loc[a, b] = abs(i - j)
    stab = corpus_wide_stability(
        ids,
        ward_dist=dist,
        svd_euclidean_dist=dist,
        svd_cosine_dist=dist,
        k=2,
    )
    assert stab == 1.0


def test_lemma_table_rows_hide_internal_prefix():
    rows = build_phase_rows(
        pd.Series([0.8], index=["clean_lemma=אמר"]),
        pd.Series(dtype=float),
        pd.Series(dtype=float),
    )
    assert rows["top"][0]["signature"] == "אמר"


def test_nearest_group_uses_embedding_centroids():
    embedding = pd.DataFrame(
        [[1.0, 0.0], [0.9, 0.1], [0.8, 0.2], [-1.0, 0.0]],
        index=[1, 2, 3, 4],
    )
    nearest = nearest_group_by_centroid(embedding, [1], [[2, 3], [4]])
    assert nearest == [2, 3]


def test_ward_artifact_ids_follow_three_view_threshold():
    rng = np.random.default_rng(12)
    embedding = rng.normal(size=(8, 4))
    ids = list(range(100, 108))
    Z = linkage(embedding, method="ward")
    flagged = ward_artifact_document_ids(
        embedding,
        Z,
        ids,
        k=5,
        threshold=1.01,
    )
    # Every possible score is <= 1; threshold above 1 flags every leaf.
    assert flagged == set(ids)


def test_ward_artifact_leaf_is_gray_and_italic():
    embedding = np.array([[0.0, 0.0], [1.0, 0.0], [3.0, 0.0]])
    Z = linkage(embedding, method="ward")
    fig = make_dendrogram_figure(
        Z,
        document_ids=[10, 11, 12],
        leaf_labels=["A", "B", "C"],
        leaf_identity_colors=["red", "green", "blue"],
        cluster_ids=np.array([1, 1, 2]),
        cluster_colors={1: "orange", 2: "purple"},
        cut_height=1.5,
        ward_artifact_document_ids={11},
    )
    annotation = next(a for a in fig.layout.annotations if "B" in a.text)
    assert annotation.text == '<span style="color:#808080"><i>B</i></span>'
    assert annotation.font.color == "#808080"


def test_custom_colored_ward_artifact_stays_colored_and_italic():
    embedding = np.array([[0.0, 0.0], [1.0, 0.0], [3.0, 0.0]])
    Z = linkage(embedding, method="ward")
    fig = make_dendrogram_figure(
        Z,
        document_ids=[10, 11, 12],
        leaf_labels=["A", "B", "C"],
        leaf_identity_colors=["red", "green", "blue"],
        cluster_ids=np.array([1, 1, 2]),
        cluster_colors={1: "orange", 2: "purple"},
        cut_height=1.5,
        ward_artifact_document_ids={11},
        leaf_keeps_artifact_color=[False, True, False],
    )
    annotation = next(a for a in fig.layout.annotations if "B" in a.text)
    assert annotation.text == '<span style="color:green"><i>B</i></span>'
    assert annotation.font.color == "green"
    assert annotation.font.size == 13


def test_average_linkage_keeps_book_names_and_colors():
    rng = np.random.default_rng(0)
    embedding = rng.normal(size=(8, 3))
    labels = [f"Book{i}" for i in range(8)]
    colors = ["#D62728", "#1414F5", "#1BBB1B", "#29A9E0", "#E755CA", "#CEA609", "#252E7E", "#257E52"]
    Z = fit_linkage(embedding, method="average", metric="euclidean")
    fig = make_dendrogram_figure(
        Z,
        document_ids=list(range(8)),
        leaf_labels=labels,
        leaf_identity_colors=colors,
        cluster_ids=np.ones(8, dtype=int),
        cluster_colors={1: "#1F77B4"},
        cut_height=float(Z[:, 2].max()) * 0.5,
    )
    texts = [
        a.text
        for a in fig.layout.annotations
        if isinstance(a.text, str) and a.text.startswith("<span")
    ]
    assert len(texts) == 8
    assert all("Book" in text for text in texts)
    assert all('style="color:#' in text for text in texts)
    assert all("<i>" not in text for text in texts)


def test_cluster_label_overlays_match_branch_colors():
    embedding = np.array([[0.0, 0.0], [1.0, 0.0], [3.0, 0.0], [4.0, 0.0]])
    Z = linkage(embedding, method="ward")
    kwargs = dict(
        document_ids=[10, 11, 12, 13],
        cluster_ids=np.array([1, 1, 2, 2]),
        cluster_colors={1: "#111111", 2: "#222222"},
        cut_height=1.5,
        cluster_label_texts={1: "C1", 2: "C2"},
        show_cluster_label_ids={1, 2},
    )
    fig = make_dendrogram_figure(
        Z,
        leaf_labels=["A", "B", "C", "D"],
        leaf_identity_colors=["red", "green", "blue", "yellow"],
        **kwargs,
    )
    assert fig.data[-1].name == "leaves"
    assert not any(t.name == "cluster-labels" for t in fig.data)
    assert not any(a.text in ("C1", "C2") for a in fig.layout.annotations)
    rows = cluster_label_overlays(Z, **kwargs)
    assert {r["text"]: r["color"] for r in rows} == {
        "C1": "#111111",
        "C2": "#222222",
    }
    assert all(r["y"] > 0 for r in rows)
    assert len({r["y"] for r in rows}) == 1
    assert all(r["font_size"] >= 24 for r in rows)
    assert all("calc(" in r["left"] and "calc(" in r["bottom"] for r in rows)

    embedded = make_dendrogram_figure(
        Z,
        leaf_labels=["A", "B", "C", "D"],
        leaf_identity_colors=["red", "green", "blue", "yellow"],
        embed_cluster_labels=True,
        **kwargs,
    )
    c_anns = [a for a in embedded.layout.annotations if a.text in ("C1", "C2")]
    assert {a.text: a.font.color for a in c_anns} == {
        "C1": "#111111",
        "C2": "#222222",
    }


def test_mixed_link_color_is_light_gray():
    from dss_clustering.pipeline.dendrogram import MIXED_LINK_COLOR

    assert MIXED_LINK_COLOR == "#9ca3af"


def test_links_above_cut_use_mixed_link_color():
    from dss_clustering.pipeline.dendrogram import MIXED_LINK_COLOR

    embedding = np.array([[0.0, 0.0], [1.0, 0.0], [3.0, 0.0], [4.0, 0.0]])
    Z = linkage(embedding, method="ward")
    cut = float(Z[:, 2].max()) * 0.5
    fig = make_dendrogram_figure(
        Z,
        document_ids=[10, 11, 12, 13],
        leaf_labels=["A", "B", "C", "D"],
        leaf_identity_colors=["red", "green", "blue", "yellow"],
        cluster_ids=np.array([1, 1, 2, 2]),
        cluster_colors={1: "#111111", 2: "#222222"},
        cut_height=cut,
    )
    above = [
        t
        for t in fig.data
        if t.name != "cut"
        and t.mode == "lines"
        and t.y is not None
        and max(t.y) > cut + 1e-9
    ]
    assert above
    assert all(t.line.color == MIXED_LINK_COLOR for t in above)


def test_view_zoom_narrows_axis_ranges():
    embedding = np.array([[0.0, 0.0], [1.0, 0.0], [3.0, 0.0], [4.0, 0.0]])
    Z = linkage(embedding, method="ward")
    full = make_dendrogram_figure(
        Z,
        document_ids=[10, 11, 12, 13],
        leaf_labels=["A", "B", "C", "D"],
        leaf_identity_colors=["red", "green", "blue", "yellow"],
        cluster_ids=np.array([1, 1, 2, 2]),
        cluster_colors={1: "#111111", 2: "#222222"},
        cut_height=1.5,
        view_zoom=1.0,
    )
    zoomed = make_dendrogram_figure(
        Z,
        document_ids=[10, 11, 12, 13],
        leaf_labels=["A", "B", "C", "D"],
        leaf_identity_colors=["red", "green", "blue", "yellow"],
        cluster_ids=np.array([1, 1, 2, 2]),
        cluster_colors={1: "#111111", 2: "#222222"},
        cut_height=1.5,
        view_zoom=2.0,
    )
    full_x = full.layout.xaxis.range[1] - full.layout.xaxis.range[0]
    zoom_x = zoomed.layout.xaxis.range[1] - zoomed.layout.xaxis.range[0]
    assert zoom_x < full_x
    assert zoomed.layout.xaxis.fixedrange is False


def test_cluster_label_overlays_hidden_except_pins():
    embedding = np.array([[0.0, 0.0], [1.0, 0.0], [3.0, 0.0]])
    Z = linkage(embedding, method="ward")
    rows = cluster_label_overlays(
        Z,
        document_ids=[10, 11, 12],
        cluster_ids=np.array([1, 1, 2]),
        cluster_colors={1: "orange", 2: "purple"},
        cut_height=1.5,
        cluster_label_texts={1: "C1", 2: "C2"},
        show_cluster_label_ids={2},
    )
    assert [r["text"] for r in rows] == ["C2"]
    assert rows[0]["color"] == "purple"


def test_cluster_label_overlays_empty_when_all_hidden():
    embedding = np.array([[0.0, 0.0], [1.0, 0.0], [3.0, 0.0]])
    Z = linkage(embedding, method="ward")
    fig = make_dendrogram_figure(
        Z,
        document_ids=[10, 11, 12],
        leaf_labels=["A", "B", "C"],
        leaf_identity_colors=["red", "green", "blue"],
        cluster_ids=np.array([1, 1, 2]),
        cluster_colors={1: "orange", 2: "purple"},
        cut_height=1.5,
    )
    assert not any(t.name == "cluster-labels" for t in fig.data)
    assert not any(
        isinstance(a.text, str) and a.text in ("C1", "C2")
        for a in fig.layout.annotations
    )
    rows = cluster_label_overlays(
        Z,
        document_ids=[10, 11, 12],
        cluster_ids=np.array([1, 1, 2]),
        cluster_colors={1: "orange", 2: "purple"},
        cut_height=1.5,
        cluster_label_texts={1: "C1", 2: "C2"},
        show_cluster_label_ids=set(),
    )
    assert rows == []
    assert fig.data[-1].name == "leaves"


def test_sync_labeled_cluster_ids_defaults_and_prunes():
    """Pins-only visibility: first paint all on; prune dead; add new as shown."""
    from types import SimpleNamespace

    from dss_clustering.states.dendrogram_state import DendrogramState

    state = SimpleNamespace(
        labeled_cluster_ids=[],
        cluster_rows=[],
    )
    DendrogramState._sync_labeled_cluster_ids(state, [1, 2, 3])
    assert state.labeled_cluster_ids == ["1", "2", "3"]

    state.cluster_rows = [{"id": 1}, {"id": 2}, {"id": 3}]
    state.labeled_cluster_ids = ["1", "3"]
    DendrogramState._sync_labeled_cluster_ids(state, [2, 3, 4])
    assert state.labeled_cluster_ids == ["3", "4"]


def test_renumber_clusters_follows_leaf_order_and_palette():
    """Leftmost cluster becomes C1 and takes the first palette color."""
    rng = np.random.default_rng(0)
    embedding = rng.normal(size=(6, 2))
    Z = linkage(embedding, method="ward", optimal_ordering=True)
    cut = float(Z[:, 2].max()) * 0.4
    raw = cut_clusters(Z, cut)
    leaves = list(dendrogram(Z, no_plot=True)["leaves"])
    assert int(raw[leaves[0]]) != 1  # SciPy id is not leftmost-first

    remapped = renumber_clusters_by_leaf_order(Z, raw)
    leaf_ids = [int(remapped[obs]) for obs in leaves]
    assert leaf_ids[0] == 1
    # New ids appear left → right as 1, 2, 3, …
    first_seen: list[int] = []
    for cid in leaf_ids:
        if cid not in first_seen:
            first_seen.append(cid)
    assert first_seen == list(range(1, len(first_seen) + 1))

    unique = sorted({int(c) for c in remapped})
    palette = cluster_palette(len(unique))
    assert remapped[leaves[0]] == 1
    assert palette[0] == CLUSTER_PALETTE[0]
