"""Saved plots manager: list / get / delete and redrawing from saved JSON."""

from __future__ import annotations

import numpy as np
import pytest
import reflex as rx
from scipy.cluster.hierarchy import linkage
from sqlalchemy import create_engine
from sqlmodel import Session

from dss_clustering import repository
from dss_clustering.pipeline.plot_snapshot import build_3d_data, build_tree_data
from dss_clustering.pipeline.saved_plot_figures import (
    describe_saved_plot,
    figure_from_3d,
    figure_from_tree,
)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'plots.sqlite'}")
    monkeypatch.setattr(rx, "session", lambda: Session(eng))
    return eng


def _save(name, kind="3d", data=None, config=None, n_items=1):
    return repository.save_plot(
        name, kind, config or {"schema_version": 1}, data or {"points": []},
        n_items=n_items,
    )


def test_list_is_empty_before_the_table_exists(engine):
    assert repository.list_saved_plots() == []


def test_list_is_newest_first_and_leaves_out_the_big_blobs(engine):
    _save("first")
    _save("second", kind="dendrogram")
    rows = repository.list_saved_plots()
    assert [r["name"] for r in rows] == ["second", "first"]
    assert set(rows[0]) == {"id", "name", "kind", "n_items", "created_at"}


def test_get_returns_config_and_data_or_none(engine):
    saved = _save("keep", data={"points": [1, 2]}, config={"schema_version": 1, "k": 9})
    got = repository.get_saved_plot(saved["id"])
    assert got["data"] == {"points": [1, 2]}
    assert got["config"]["k"] == 9
    assert repository.get_saved_plot(9999) is None


def test_delete_removes_one_row_and_reports_a_missing_id(engine):
    a = _save("a")
    b = _save("b")
    assert repository.delete_saved_plot(a["id"]) is True
    assert repository.delete_saved_plot(a["id"]) is False
    assert [r["id"] for r in repository.list_saved_plots()] == [b["id"]]


def test_a_deleted_name_can_be_saved_again(engine):
    a = _save("a")
    repository.delete_saved_plot(a["id"])
    _save("a")


def _points_data():
    coords = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]])
    rows = [
        {"id": 1, "short": "Gen", "label": "Genesis", "corpus": "A",
         "color": "#111111", "visible": True, "has_label": True},
        {"id": 2, "short": "Exo", "label": "Exodus", "corpus": "A",
         "color": "#222222", "visible": False, "has_label": False},
        {"id": 3, "short": "Lev", "label": "Leviticus", "corpus": "B",
         "color": "#333333", "visible": True, "has_label": False},
    ]
    return build_3d_data(
        coords=coords, doc_ids=[1, 2, 3], book_rows=rows, cluster_of={},
        all_labels=False, axis_titles=("A", "B", "C"), method_note="SVD",
    )


def test_3d_figure_skips_hidden_books_and_matches_label_colors():
    figure, hidden = figure_from_3d(_points_data(), plot_id=7)
    trace = figure.data[0]
    assert hidden == 1
    assert list(trace.x) == [1.0, 7.0]
    assert trace.mode == "markers"
    assert list(trace.marker.color) == ["#111111", "#333333"]
    anns = list(figure.layout.scene.annotations or ())
    assert len(anns) == 1
    assert anns[0].text == "Gen"
    assert anns[0].font.color == "#111111"
    assert figure.layout.uirevision == "saved-plot-7"


def test_3d_figure_with_every_book_hidden_is_a_clear_error():
    data = _points_data()
    for point in data["points"]:
        point["visible"] = False
    with pytest.raises(ValueError, match="hidden"):
        figure_from_3d(data)


def _tree_data():
    rng = np.random.default_rng(1)
    Z = linkage(rng.normal(size=(5, 3)), method="ward")
    ids = [10, 11, 12, 13, 14]
    data = build_tree_data(
        Z=Z, doc_ids=ids, leaf_order=ids,
        books={str(i): {"short": f"B{i}", "label": f"Book {i}", "corpus": "A",
                        "color": "#445566"} for i in ids},
        cluster_of={"10": 1, "11": 1, "12": 2, "13": 2, "14": 2},
        cluster_color={"1": "#aa0000", "2": "#00aa00"},
        ward_artifact_ids=[11], cut_height=float(Z[-2, 2]) * 0.9,
        linkage_method="ward", distance_metric="euclidean",
    )
    return data


def test_tree_figure_redraws_from_the_saved_linkage():
    figure, width = figure_from_tree(_tree_data(), {"plot": {"document_color_override": {"10": "#ffffff"}}})
    assert len(figure.data) > 0
    assert width >= 320


def test_tree_figure_short_mode_embeds_all_cluster_labels():
    figure, _ = figure_from_tree(
        _tree_data(),
        {"plot": {"cluster_label_mode": "short", "labeled_cluster_ids": []}},
    )
    texts = {a.text for a in figure.layout.annotations if isinstance(a.text, str)}
    assert {"C1", "C2"} <= texts


def test_tree_figure_hidden_mode_embeds_only_pinned_labels():
    figure, _ = figure_from_tree(
        _tree_data(),
        {"plot": {"cluster_label_mode": "hidden", "labeled_cluster_ids": ["2"]}},
    )
    texts = {a.text for a in figure.layout.annotations if isinstance(a.text, str)}
    assert "C2" in texts
    assert "C1" not in texts


def test_tree_figure_rejects_a_matrix_that_does_not_match_its_books():
    data = _tree_data()
    data["linkage"] = data["linkage"][:-1]
    with pytest.raises(ValueError, match="does not match"):
        figure_from_tree(data, {})


def test_describe_lists_how_each_kind_was_made():
    lines3d = describe_saved_plot(
        "3d", {"analysis": {"feature_mode": "lemma"}, "plot": {"method": "svd"}},
        _points_data(),
    )
    assert "3 books, 1 hidden" in lines3d
    assert "Method: SVD" in lines3d
    assert "Features: lemma" in lines3d
    lines_tree = describe_saved_plot("dendrogram", {}, _tree_data())
    assert "5 books" in lines_tree
    assert any(line.startswith("Cut height") for line in lines_tree)
