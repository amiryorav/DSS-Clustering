"""Click helper for Plotly customdata."""

from __future__ import annotations

from dss_clustering.pipeline.clicks import (
    extract_clicked_cluster_id,
    extract_clicked_document_id,
    extract_clicked_point_number,
)
from dss_clustering.pipeline.plotting import LABEL_FONT_SIZE, make_3d_scatter


def test_extract_from_3d_bare_id():
    assert extract_clicked_document_id({"points": [{"customdata": 7}]}) == 7


def test_extract_from_dendrogram_pair():
    assert (
        extract_clicked_document_id({"points": [{"customdata": [12, 3]}]}) == 12
    )


def test_extract_cluster_id_from_c_label():
    assert extract_clicked_cluster_id({"points": [{"customdata": [2]}]}) == 2
    assert extract_clicked_cluster_id({"points": [{"customdata": 4}]}) == 4


def test_extract_missing_points():
    assert extract_clicked_document_id({}) is None
    assert extract_clicked_document_id({"points": []}) is None


def test_extract_reflex_plotly_point_list():
    payload = [{"curveNumber": 0, "pointNumber": 4, "x": 1.0}]
    assert extract_clicked_point_number(payload) == 4


def test_3d_scatter_customdata_is_plain_per_point_list():
    figure = make_3d_scatter(
        [0.0],
        [1.0],
        [2.0],
        labels=["A"],
        hover_labels=["Book A"],
        colors=["#123456"],
        document_ids=[17],
        axis_titles=("x", "y", "z"),
        show_labels=True,
    )

    assert figure.data[0].customdata == ([17],)


def _scatter(labels, show_labels):
    return make_3d_scatter(
        [0.0, 1.0],
        [1.0, 2.0],
        [2.0, 3.0],
        labels=labels,
        hover_labels=["Book A", "Book B"],
        colors=["#123456", "#654321"],
        document_ids=[1, 2],
        axis_titles=("x", "y", "z"),
        show_labels=show_labels,
        label_colors=["#c8c8c8", "#D62728"],
    )


def test_3d_scatter_uses_markers_and_scene_annotations_for_names():
    figure = _scatter(["", "B"], show_labels=False)

    assert figure.data[0].mode == "markers"
    anns = list(figure.layout.scene.annotations or ())
    assert len(anns) == 1
    assert anns[0].text == "B"
    assert anns[0].font.size == LABEL_FONT_SIZE
    assert anns[0].font.color == "#D62728"


def test_3d_scatter_no_annotations_when_no_names():
    figure = _scatter(["", ""], show_labels=False)

    assert figure.data[0].mode == "markers"
    assert list(figure.layout.scene.annotations or ()) == []


def test_3d_scatter_annotation_per_visible_label():
    figure = _scatter(["A", "B"], show_labels=True)

    anns = list(figure.layout.scene.annotations or ())
    assert [a.text for a in anns] == ["A", "B"]
    assert all(a.font.size == LABEL_FONT_SIZE for a in anns)


def test_3d_scatter_colors_each_annotation():
    figure = make_3d_scatter(
        [0.0, 1.0],
        [1.0, 2.0],
        [2.0, 3.0],
        labels=["", "B"],
        hover_labels=["Book A", "Book B"],
        colors=["#123456", "#654321"],
        document_ids=[1, 2],
        axis_titles=("x", "y", "z"),
        show_labels=False,
        label_colors=["#c8c8c8", "#D62728"],
    )

    anns = list(figure.layout.scene.annotations or ())
    assert len(anns) == 1
    assert anns[0].font.color == "#D62728"
