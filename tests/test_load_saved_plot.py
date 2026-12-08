"""Loading every setting back from a saved plot."""

from __future__ import annotations

import math

import pytest
import reflex as rx
from sqlalchemy import create_engine
from sqlmodel import Session

from dss_clustering import repository
from dss_clustering.pipeline.plot_snapshot import (
    build_config,
    camera_to_angles,
    restore_settings,
)
from dss_clustering.states.saved_plot_loader_state import option_label


def _saved_3d(**plot_overrides):
    plot = {
        "method": "umap",
        "dim_x": 2,
        "dim_y": "3",
        "dim_z": 4,
        "umap_n_neighbors": 30,
        "umap_min_dist": 0.25,
        "tsne_perplexity": 12.0,
        "color_mode": "cluster",
        "label_mode": "short",
        "labeled_document_ids": ["1", "2", "99"],
        "hidden_document_ids": ["3"],
        "camera": {"eye": {"x": 1.0, "y": 1.0, "z": 1.0}},
        "mark_ward_artifacts": True,
        "corpus_default_color": {"dss": "#123456"},
        "document_color_override": {"1": "#ff0000", "99": "#00ff00"},
        "document_cluster_color_override": {"2": "#0000ff"},
        **plot_overrides,
    }
    analysis = {
        "selected_document_ids": [1, 2, 3, 99],
        "feature_mode": "lemma",
        "excluded_fragments": {"1": ["f1"], "99": ["f2"]},
    }
    return {
        "kind": "3d",
        "name": "map one",
        "config": build_config("3d", analysis, plot),
        "data": {},
    }


def test_values_come_back_typed_and_complete():
    restored = restore_settings(_saved_3d(), {1, 2, 3})
    plot = restored["plot"]
    assert plot["method"] == "umap"
    assert (plot["dim_x"], plot["dim_y"], plot["dim_z"]) == (2, 3, 4)
    assert plot["umap_n_neighbors"] == 30 and plot["umap_min_dist"] == 0.25
    assert plot["color_mode"] == "cluster" and plot["label_mode"] == "short"
    assert plot["hidden_document_ids"] == ["3"]
    assert restored["mark_ward_artifacts"] is True


def test_custom_labels_and_colors_round_trip():
    restored = restore_settings(_saved_3d(), {1, 2, 3, 99})
    assert restored["plot"]["labeled_document_ids"] == ["1", "2", "99"]
    colors = restored["colors"]
    assert colors["document_color_override"] == {"1": "#ff0000", "99": "#00ff00"}
    assert colors["document_cluster_color_override"] == {"2": "#0000ff"}
    assert colors["corpus_default_color"] == {"dss": "#123456"}


def test_unknown_books_are_dropped_and_counted():
    restored = restore_settings(_saved_3d(), {1, 2, 3})
    assert restored["analysis"]["selected_document_ids"] == [1, 2, 3]
    assert restored["dropped_books"] == 1
    assert restored["plot"]["labeled_document_ids"] == ["1", "2"]
    assert restored["colors"]["document_color_override"] == {"1": "#ff0000"}
    assert restored["analysis"]["excluded_fragments"] == {"1": ["f1"]}


def test_nothing_is_dropped_when_the_catalog_is_unknown():
    restored = restore_settings(_saved_3d(), None)
    assert restored["dropped_books"] == 0
    assert 99 in restored["analysis"]["selected_document_ids"]


def test_bad_or_missing_values_fall_back_to_defaults():
    restored = restore_settings(
        _saved_3d(method="nope", color_mode="x", label_mode=None, dim_x="abc",
                  umap_n_neighbors=None, camera=None),
        None,
    )
    plot = restored["plot"]
    assert plot["method"] == "svd"
    assert plot["color_mode"] == "identity" and plot["label_mode"] == "hidden"
    assert plot["dim_x"] == 1
    assert plot["umap_n_neighbors"] == 15
    assert plot["camera_angles"] is None


def test_older_saves_take_the_ward_flag_from_the_feature_mode():
    saved = _saved_3d()
    del saved["config"]["plot"]["mark_ward_artifacts"]
    assert restore_settings(saved, None)["mark_ward_artifacts"] is False
    saved["config"]["analysis"]["feature_mode"] = "morphology"
    assert restore_settings(saved, None)["mark_ward_artifacts"] is True


def test_a_saved_tree_restores_analysis_and_colors_but_no_map_settings():
    saved = {
        "kind": "dendrogram",
        "name": "tree one",
        "config": build_config(
            "dendrogram",
            {"selected_document_ids": [1, 2], "feature_mode": "morphology"},
            {
                "mark_ward_artifacts": False,
                "document_color_override": {"1": "#abcdef"},
                "cluster_label_mode": "hidden",
                "labeled_cluster_ids": ["2"],
                "cluster_color_override": {"2": "#ff0000"},
                "color_mode": "cluster",
            },
        ),
        "data": {},
    }
    restored = restore_settings(saved, None)
    assert restored["plot"] is None
    assert restored["dendrogram"] == {
        "color_mode": "cluster",
        "cluster_label_mode": "hidden",
        "labeled_cluster_ids": ["2"],
        "cluster_color_override": {"2": "#ff0000"},
    }
    assert restored["mark_ward_artifacts"] is False
    assert restored["colors"]["document_color_override"] == {"1": "#abcdef"}
    assert restored["colors"]["document_cluster_color_override"] == {}
    assert restored["colors"]["corpus_default_color"] is None


def test_saved_tree_short_mode_maps_to_show_all_pins():
    """Legacy short = all on-plot C-labels (empty pins → sync fills on redraw)."""
    saved = {
        "kind": "dendrogram",
        "name": "old short",
        "config": build_config(
            "dendrogram",
            {"selected_document_ids": [1, 2], "feature_mode": "lemma"},
            {
                "cluster_label_mode": "short",
                "labeled_cluster_ids": [],
                "cluster_color_override": {},
                "color_mode": "identity",
            },
        ),
        "data": {},
    }
    restored = restore_settings(saved, None)
    assert restored["dendrogram"]["cluster_label_mode"] == "short"
    assert restored["dendrogram"]["labeled_cluster_ids"] == []


def test_camera_angles_invert_the_camera_pads():
    azimuth = math.radians(45.0)
    elevation = math.radians(35.0)
    distance = 2.17
    eye = {
        "x": distance * math.cos(elevation) * math.cos(azimuth),
        "y": distance * math.cos(elevation) * math.sin(azimuth),
        "z": distance * math.sin(elevation),
    }
    az, el, dist = camera_to_angles({"eye": eye})
    assert (round(az, 6), round(el, 6), round(dist, 6)) == (45.0, 35.0, 2.17)
    assert camera_to_angles({}) is None
    assert camera_to_angles({"eye": {"x": 0, "y": 0, "z": 0}}) is None


def test_option_label_names_the_kind_and_size():
    assert option_label({"name": "a", "kind": "3d", "n_items": 5}) == "a (3D, 5 books)"
    assert option_label({"name": "b", "kind": "dendrogram", "n_items": 7}) == "b (Tree, 7 books)"


@pytest.fixture
def engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'plots.sqlite'}")
    monkeypatch.setattr(rx, "session", lambda: Session(eng))
    return eng


def test_a_deleted_plot_cannot_be_loaded(engine):
    saved = repository.save_plot("gone", "3d", {}, {}, n_items=1)
    repository.delete_saved_plot(saved["id"])
    assert repository.get_saved_plot(saved["id"]) is None
