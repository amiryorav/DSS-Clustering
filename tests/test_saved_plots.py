"""Saving plots to the local SQLite database: repository and payload shapes."""

from __future__ import annotations

import json

import numpy as np
import pytest
import reflex as rx
from scipy.cluster.hierarchy import linkage
from sqlalchemy import create_engine
from sqlmodel import Session, select

from dss_clustering import repository
from dss_clustering.models import SavedPlot
from dss_clustering.pipeline.plot_snapshot import (
    SCHEMA_VERSION,
    build_3d_data,
    build_config,
    build_tree_data,
)
from dss_clustering.states.saved_plot_state import (
    MAX_NAME_LENGTH,
    validate_plot_name,
)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """A throwaway SQLite file standing in for ``rx.session()``."""
    eng = create_engine(f"sqlite:///{tmp_path / 'plots.sqlite'}")
    monkeypatch.setattr(rx, "session", lambda: Session(eng))
    return eng


def _save(name="Run A", kind="3d", **kwargs):
    return repository.save_plot(
        name,
        kind,
        {"schema_version": 1, "analysis": {}, "plot": {}},
        {"schema_version": 1, "points": []},
        **kwargs,
    )


def test_save_creates_the_table_and_stores_the_row(engine):
    saved = _save("  Run A  ", n_items=3)
    assert saved["name"] == "Run A"
    assert saved["kind"] == "3d"
    assert saved["n_items"] == 3
    with Session(engine) as session:
        rows = session.exec(select(SavedPlot)).all()
    assert len(rows) == 1
    assert rows[0].config["schema_version"] == 1
    assert rows[0].data == {"schema_version": 1, "points": []}


def test_duplicate_name_for_the_same_kind_is_refused(engine):
    _save("Run A")
    with pytest.raises(repository.DuplicateNameError):
        _save("Run A")
    with Session(engine) as session:
        assert len(session.exec(select(SavedPlot)).all()) == 1


def test_same_name_is_fine_for_the_other_kind(engine):
    _save("Run A", kind="3d")
    _save("Run A", kind="dendrogram")
    with Session(engine) as session:
        assert len(session.exec(select(SavedPlot)).all()) == 2


def test_database_uniqueness_backs_up_the_pre_check(engine):
    """Two writers that both pass the pre-check still cannot store a twin."""
    _save("Run A")
    with Session(engine) as session:
        session.add(SavedPlot(name="Run A", kind="3d", config={}, data={}))
        with pytest.raises(Exception):  # noqa: B017 - IntegrityError
            session.commit()


def test_bad_names_and_kinds_are_rejected(engine):
    with pytest.raises(ValueError):
        _save("   ")
    with pytest.raises(ValueError):
        _save("x", kind="grid")


def test_validate_plot_name():
    assert validate_plot_name("  ok  ") == ("ok", "")
    assert validate_plot_name("   ")[1]
    assert validate_plot_name("x" * (MAX_NAME_LENGTH + 1))[1]
    assert validate_plot_name("x" * MAX_NAME_LENGTH)[1] == ""


def test_3d_payload_keeps_hidden_books_with_coordinates():
    coords = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]])
    book_rows = [
        {"id": 1, "short": "Gen", "label": "Genesis", "corpus": "A",
         "color": "#111111", "visible": True, "has_label": True},
        {"id": 2, "short": "Exo", "label": "Exodus", "corpus": "A",
         "color": "#222222", "visible": False, "has_label": False},
        {"id": 3, "short": "Lev", "label": "Leviticus", "corpus": "B",
         "color": "#333333", "visible": True, "has_label": False},
    ]
    data = build_3d_data(
        coords=coords,
        doc_ids=[1, 2, 3],
        book_rows=book_rows,
        cluster_of={"1": 0, "3": 1},
        all_labels=False,
        axis_titles=("SV1", "SV2", "SV3"),
        method_note="SVD",
    )
    assert data["schema_version"] == SCHEMA_VERSION
    assert data["axis_titles"] == ["SV1", "SV2", "SV3"]
    points = {p["id"]: p for p in data["points"]}
    assert set(points) == {1, 2, 3}
    assert (points[2]["x"], points[2]["y"], points[2]["z"]) == (4.0, 5.0, 6.0)
    assert points[2]["visible"] is False
    assert points[1]["label_shown"] is True and points[3]["label_shown"] is False
    assert points[1]["cluster"] == 0 and points[2]["cluster"] is None
    assert points[1]["color"] == "#111111"
    json.dumps(data)  # must be storable as JSON


def test_3d_payload_all_labels_marks_every_book_labeled():
    data = build_3d_data(
        coords=np.zeros((2, 3)),
        doc_ids=[1, 2],
        book_rows=[],
        cluster_of={},
        all_labels=True,
        axis_titles=("X", "Y", "Z"),
        method_note="",
    )
    assert all(p["label_shown"] for p in data["points"])


def test_tree_payload_has_the_linkage_and_leaf_order():
    rng = np.random.default_rng(0)
    Z = linkage(rng.normal(size=(4, 3)), method="ward")
    data = build_tree_data(
        Z=Z,
        doc_ids=[10, 11, 12, 13],
        leaf_order=[12, 10, 13, 11],
        books={"10": {"short": "Gen", "label": "Genesis", "corpus": "A",
                      "color": "#111111"}},
        cluster_of={"10": 0, "11": 0, "12": 1, "13": 1},
        cluster_color={"0": "#aa0000", "1": "#00aa00"},
        ward_artifact_ids=[11],
        cut_height=1.5,
        linkage_method="ward",
        distance_metric="euclidean",
    )
    assert len(data["linkage"]) == 3 and len(data["linkage"][0]) == 4
    assert data["leaf_order"] == [12, 10, 13, 11]
    assert data["document_ids"] == [10, 11, 12, 13]
    leaves = {leaf["id"]: leaf for leaf in data["leaves"]}
    assert leaves[10]["book"] == "Gen" and leaves[10]["cluster"] == 0
    assert leaves[11]["ward_artifact"] is True
    assert leaves[12]["ward_artifact"] is False
    assert data["clusters"] == {"0": "#aa0000", "1": "#00aa00"}
    assert data["cut_height"] == 1.5
    json.dumps(data)


def test_config_carries_analysis_and_plot_settings():
    config = build_config("3d", {"k": 5}, {"method": "svd"})
    assert config == {
        "schema_version": SCHEMA_VERSION,
        "kind": "3d",
        "analysis": {"k": 5},
        "plot": {"method": "svd"},
    }
