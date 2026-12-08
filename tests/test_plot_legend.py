"""Live plot legend: color grouping and sections."""

from __future__ import annotations

from dss_clustering.pipeline.plot_legend import (
    build_legend_model,
    color_key,
    css_color,
    custom_groups,
    legend_data_rows,
    legend_display_rows,
    legend_export_payload,
    normalize_color,
)


def _point(i, book, corpus, color, cluster=1, visible=True, label=False):
    return {
        "id": i,
        "book": book,
        "corpus": corpus,
        "color": color,
        "cluster": cluster,
        "visible": visible,
        "label_shown": label,
        "x": 0.0,
        "y": 0.0,
        "z": 0.0,
    }


def _panel_3d(points, *, overrides=None, color_mode="identity", tag="A", cluster_overrides=None):
    return {
        "tag": tag,
        "kind": "3d",
        "config": {
            "plot": {
                "color_mode": color_mode,
                "corpus_default_color": {"Bible": "#1414F5", "DSS": "#1BBB1B"},
                "document_color_override": overrides or {},
                "document_cluster_color_override": cluster_overrides or {},
            }
        },
        "data": {"points": points},
    }


def _panel_tree(leaves, clusters, *, overrides=None, tag="B"):
    return {
        "tag": tag,
        "kind": "dendrogram",
        "config": {
            "plot": {
                "corpus_default_color": {"Bible": "#1414F5", "DSS": "#1BBB1B"},
                "document_color_override": overrides or {},
            }
        },
        "data": {
            "document_ids": [leaf["id"] for leaf in leaves],
            "leaf_order": [leaf["id"] for leaf in leaves],
            "leaves": leaves,
            "clusters": clusters,
        },
    }


def _leaf(i, book, corpus, color, cluster, artifact=False):
    return {
        "id": i,
        "book": book,
        "corpus": corpus,
        "color": color,
        "cluster": cluster,
        "ward_artifact": artifact,
    }


def test_normalize_color_equates_hex_rgb_and_rgba():
    assert normalize_color("#f00") == (255, 0, 0, 1.0)
    assert normalize_color("#FF0000") == normalize_color("rgb(255, 0, 0)")
    assert normalize_color("rgba(255,0,0,1)") == normalize_color("#ff0000ff")
    assert color_key("#FF0000") == color_key("rgb(255,0,0)")


def test_normalize_color_keeps_opacity_differences():
    assert color_key("rgba(255,0,0,0.5)") != color_key("#ff0000")
    assert css_color("rgba(255,0,0,0.5)") == "rgba(255,0,0,0.5)"
    assert css_color("rgb(255,0,0)") == "#FF0000"
    assert normalize_color("not a color") is None


def test_custom_books_are_grouped_by_color_and_not_counted_in_corpus():
    points = [
        _point(1, "Gen", "Bible", "#1414F5"),
        _point(2, "Eccl", "Bible", "#D62728"),
        _point(3, "Esth", "Bible", "rgb(214, 39, 40)"),
        _point(4, "1QS", "DSS", "#1BBB1B"),
        _point(5, "1QM", "DSS", "#E755CA"),
    ]
    panel = _panel_3d(points, overrides={"2": "#D62728", "3": "rgb(214, 39, 40)", "5": "#E755CA"})
    sections = build_legend_model([panel])
    assert [s["title"] for s in sections] == ["Document colors"]
    entries = {e["name"]: e for e in sections[0]["entries"]}
    assert entries["Bible"]["documents"] == ["Gen"]
    assert entries["DSS"]["documents"] == ["1QS"]
    assert entries["Custom group 1"]["documents"] == ["Eccl", "Esth"]
    assert entries["Custom group 2"]["documents"] == ["1QM"]


def test_override_equal_to_corpus_default_stays_in_corpus():
    panel = _panel_3d([_point(1, "Gen", "Bible", "#1414f5")], overrides={"1": "#1414f5"})
    entries = build_legend_model([panel])[0]["entries"]
    assert [e["name"] for e in entries] == ["Bible"]


def test_hidden_books_are_left_out():
    points = [_point(1, "Gen", "Bible", "#1414F5"), _point(2, "Exod", "Bible", "#1414F5", visible=False)]
    entries = build_legend_model([_panel_3d(points)])[0]["entries"]
    assert entries[0]["documents"] == ["Gen"]


def test_group_names_rename_only_the_legend():
    points = [_point(1, "Eccl", "Bible", "#D62728")]
    panel = _panel_3d(points, overrides={"1": "#D62728"})
    key = build_legend_model([panel])[0]["entries"][0]["key"]
    renamed = build_legend_model([panel], group_names={key: "Late books"})
    entry = renamed[0]["entries"][0]
    assert entry["name"] == "Late books" and entry["named"]
    assert custom_groups(renamed)[0]["default_name"] == "Custom group 1"


def test_cluster_mode_lists_clusters_in_order():
    points = [
        _point(1, "Gen", "Bible", "#E31A1C", cluster=2),
        _point(2, "Exod", "Bible", "#1F77B4", cluster=1),
    ]
    sections = build_legend_model([_panel_3d(points, color_mode="cluster")])
    assert sections[0]["title"] == "Clusters"
    assert [e["name"] for e in sections[0]["entries"]] == ["C1", "C2"]


def test_tree_has_document_and_branch_sections():
    leaves = [
        _leaf(1, "Gen", "Bible", "#1414F5", 1),
        _leaf(2, "1QS", "DSS", "#1BBB1B", 2, artifact=True),
    ]
    sections = build_legend_model([_panel_tree(leaves, {"1": "#1F77B4", "2": "#E31A1C"}, tag="A")])
    titles = [s["title"] for s in sections]
    assert titles == ["Document colors", "Cluster branches"]
    branch_names = [e["name"] for e in sections[1]["entries"]]
    assert branch_names[:2] == ["C1", "C2"]
    assert "Links joining clusters" in branch_names
    assert "Cut height" in branch_names
    assert any("Ward artifact" in n for n in branch_names)
    assert all(e["symbol"] == "line" for e in sections[1]["entries"][:3])


def test_identical_document_sections_merge_across_panels():
    points = [_point(1, "Gen", "Bible", "#1414F5"), _point(2, "1QS", "DSS", "#1BBB1B")]
    leaves = [_leaf(1, "Gen", "Bible", "#1414F5", 1), _leaf(2, "1QS", "DSS", "#1BBB1B", 1)]
    sections = build_legend_model([_panel_3d(points, tag="A"), _panel_tree(leaves, {"1": "#1F77B4"}, tag="B")])
    doc_sections = [s for s in sections if s["base_title"] == "Document colors"]
    assert len(doc_sections) == 1
    assert doc_sections[0]["title"] == "Document colors"
    assert doc_sections[0]["panels"] == ["A", "B"]


def test_different_document_sections_keep_panel_letters():
    a = _panel_3d([_point(1, "Gen", "Bible", "#1414F5")], tag="A")
    b = _panel_3d([_point(1, "Gen", "Bible", "#D62728")], overrides={"1": "#D62728"}, tag="B")
    titles = [s["title"] for s in build_legend_model([a, b])]
    assert titles == ["Document colors (A)", "Document colors (B)"]


def test_legend_scope_limits_documents():
    leaves = [_leaf(1, "Gen", "Bible", "#1414F5", 1), _leaf(2, "1QS", "DSS", "#1BBB1B", 2)]
    panel = _panel_tree(leaves, {"1": "#1F77B4", "2": "#E31A1C"}, tag="A")
    panel["document_ids"] = {1}
    sections = build_legend_model([panel])
    assert [e["name"] for e in sections[0]["entries"]] == ["Bible"]
    assert [e["name"] for e in sections[1]["entries"]][0] == "C1"
    assert "Links joining clusters" not in [e["name"] for e in sections[1]["entries"]]


def test_legend_data_rows_keep_every_book():
    points = [_point(i, f"B{i}", "Bible", "#D62728") for i in range(1, 31)]
    panel = _panel_3d(points, overrides={str(i): "#D62728" for i in range(1, 31)})
    rows = legend_data_rows(build_legend_model([panel]))
    assert len(rows) == 30
    assert rows[0]["group"] == "Custom group 1"


def test_cluster_overrides_show_as_custom_in_cluster_mode():
    points = [
        _point(1, "Gen", "Bible", "#D62728", cluster=1),
        _point(2, "Exod", "Bible", "#1F77B4", cluster=1),
    ]
    sections = build_legend_model(
        [_panel_3d(points, color_mode="cluster", cluster_overrides={"1": "#D62728"})]
    )
    names = [e["name"] for e in sections[0]["entries"]]
    assert "Custom group 1" in names
    assert "C1" in names


def test_display_rows_and_export_payload_are_flat_and_compact():
    points = [_point(1, "Gen", "Bible", "#1414F5"), _point(2, "1QS", "DSS", "#1BBB1B")]
    sections = build_legend_model([_panel_3d(points)])
    rows = legend_display_rows(sections)
    assert rows[0]["kind"] == "title"
    assert any(r["kind"] == "entry" and r["name"] == "Bible" for r in rows)
    payload = legend_export_payload(sections)
    assert payload[0]["title"] == "Document colors"
    assert {e["name"] for e in payload[0]["entries"]} == {"Bible", "DSS"}


def test_tree_cluster_mode_custom_leaf_is_custom_group():
    leaves = [
        _leaf(1, "Gen", "Bible", "#D62728", 1),
        _leaf(2, "Exod", "Bible", "#1F77B4", 1),
    ]
    panel = _panel_tree(leaves, {"1": "#1F77B4"}, tag="A")
    panel["config"]["plot"]["color_mode"] = "cluster"
    panel["config"]["plot"]["document_cluster_color_override"] = {"1": "#D62728"}
    sections = build_legend_model([panel])
    leaf_section = next(s for s in sections if s["base_title"] in ("Clusters", "Document colors"))
    names = [e["name"] for e in leaf_section["entries"]]
    assert "Custom group 1" in names
