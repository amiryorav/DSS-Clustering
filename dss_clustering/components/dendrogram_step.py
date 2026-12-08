"""UI for the dendrogram pipeline step (spec §8.7)."""

from __future__ import annotations

import reflex as rx

from dss_clustering.colors import COLOR_PALETTE
from dss_clustering.components.export_bar import plot_export_bar
from dss_clustering.components.plot_legend import plot_legend
from dss_clustering.components.plot_step import _click_color_picker
from dss_clustering.components.save_plot import save_plot_controls
from dss_clustering.components.section import fold_panel
from dss_clustering.pipeline.dendrogram import (
    LINKAGE_AVERAGE,
    LINKAGE_WARD,
    METRIC_COSINE,
    METRIC_EUCLIDEAN,
)
from dss_clustering.states.dendrogram_state import DendrogramState
from dss_clustering.states.export_state import ExportState
from dss_clustering.states.plot_state import plot_root_id


def _zoom_icon(icon: str, tip: str, on_click) -> rx.Component:
    return rx.tooltip(
        rx.icon_button(
            rx.icon(icon, size=14),
            size="1",
            variant="soft",
            on_click=on_click,
            aria_label=tip,
        ),
        content=tip,
        side="top",
        side_offset=4,
    )


def _dendrogram_zoom_pad() -> rx.Component:
    """Zoom in / out / reset for the live tree."""
    return rx.hstack(
        _zoom_icon("zoom-in", "Zoom in", DendrogramState.zoom_in),
        _zoom_icon("zoom-out", "Zoom out", DendrogramState.zoom_out),
        _zoom_icon("rotate-ccw", "Reset zoom", DendrogramState.reset_zoom),
        spacing="1",
        align="center",
    )


def dendrogram_advanced() -> rx.Component:
    """Under-the-hood: linkage, distance metric, refit, and Ward artifacts."""
    from dss_clustering.components.section import under_hood

    return under_hood(
        rx.hstack(
            rx.segmented_control.root(
                rx.segmented_control.item("Ward", value=LINKAGE_WARD),
                rx.segmented_control.item("Average", value=LINKAGE_AVERAGE),
                value=DendrogramState.linkage_method,
                on_change=DendrogramState.set_linkage,
            ),
            rx.segmented_control.root(
                rx.segmented_control.item("Euclidean", value=METRIC_EUCLIDEAN),
                rx.segmented_control.item("Cosine", value=METRIC_COSINE),
                value=DendrogramState.distance_metric,
                on_change=DendrogramState.set_metric,
                disabled=DendrogramState.metric_locked,
            ),
            rx.button(
                "Refit tree",
                on_click=DendrogramState.refit,
                loading=DendrogramState.is_running,
                size="2",
                variant="soft",
            ),
            spacing="4",
            flex_wrap="wrap",
            align="center",
            width="100%",
        ),
        rx.cond(
            DendrogramState.linkage_method == LINKAGE_WARD,
            rx.vstack(
                rx.checkbox(
                    "Mark Ward artifacts as italic leaves",
                    checked=DendrogramState.mark_ward_artifacts,
                    on_change=DendrogramState.set_mark_ward_artifacts,
                    size="2",
                ),
                rx.cond(
                    DendrogramState.mark_ward_artifacts,
                    rx.text(
                        "Italic leaf = Ward artifact (top-5 three-view "
                        "overlap < 20%). A custom book color stays; other "
                        "artifact leaves are gray.",
                        color="gray",
                        size="1",
                    ),
                ),
                spacing="1",
                align="start",
            ),
        ),
    )


def _cluster_palette_picker(current_color, cluster_id) -> rx.Component:
    return rx.popover.root(
        rx.popover.trigger(
            rx.button(
                rx.box(
                    width="1.2rem",
                    height="1.2rem",
                    border_radius="sm",
                    background=current_color,
                ),
                aria_label="Choose cluster color",
                title="Change cluster color (branches, C-label, color-by-cluster)",
                variant="outline",
                size="1",
                width="2.4rem",
                height="1.7rem",
                padding="0.15rem",
            ),
        ),
        rx.popover.content(
            rx.vstack(
                rx.text("Cluster color", size="2", weight="bold"),
                rx.grid(
                    *[
                        rx.popover.close(
                            rx.button(
                                aria_label=f"Select {color}",
                                title=color,
                                width="1.5rem",
                                height="1.5rem",
                                min_width="0",
                                padding="0",
                                border_radius="sm",
                                background=color,
                                on_click=DendrogramState.set_cluster_color(
                                    cluster_id, color
                                ),
                            ),
                        )
                        for color in COLOR_PALETTE
                    ],
                    columns="5",
                    spacing="1",
                ),
                rx.popover.close(
                    rx.button(
                        "Original",
                        size="1",
                        variant="soft",
                        on_click=DendrogramState.clear_cluster_color(cluster_id),
                    ),
                ),
                spacing="2",
                align="start",
            ),
            width="auto",
        ),
    )


def _cluster_label_toggle(has_label, cluster_id) -> rx.Component:
    """Show/hide this cluster's C-label on the tree."""
    return rx.button(
        "Label",
        aria_label="Show or hide cluster label on tree",
        title="Show/hide this cluster's C-label on the tree",
        variant=rx.cond(has_label, "solid", "outline"),
        size="1",
        height="1.7rem",
        padding_x="0.4rem",
        padding_y="0.15rem",
        on_click=DendrogramState.toggle_cluster_label(cluster_id),
    )


def _cluster_row(row) -> rx.Component:
    return rx.hstack(
        rx.box(
            width="0.65rem",
            height="0.65rem",
            border_radius="sm",
            background=row["color"],
            flex_shrink="0",
        ),
        rx.text(row["label"], size="2", weight="medium", min_width="2.5rem"),
        _cluster_label_toggle(row["has_label"], row["id"]),
        _cluster_palette_picker(row["color"], row["id"]),
        spacing="2",
        align="center",
        width="100%",
    )


def _cluster_color_picker() -> rx.Component:
    """Docked palette opened by clicking a C-label on the tree."""
    return rx.cond(
        DendrogramState.cluster_color_picker_open,
        rx.box(
            rx.vstack(
                rx.hstack(
                    rx.box(
                        width="1rem",
                        height="1rem",
                        border_radius="sm",
                        background=DendrogramState.cluster_color_target_color,
                        border="1px solid var(--gray-a8)",
                    ),
                    rx.text(
                        "Color for C"
                        + DendrogramState.cluster_color_target_id.to(str),
                        size="2",
                        weight="bold",
                    ),
                    rx.spacer(),
                    rx.button(
                        "Close",
                        size="1",
                        variant="ghost",
                        on_click=DendrogramState.close_cluster_color_picker,
                    ),
                    width="100%",
                    align="center",
                ),
                rx.grid(
                    *[
                        rx.button(
                            aria_label=f"Select {color}",
                            title=color,
                            width="1.5rem",
                            height="1.5rem",
                            min_width="0",
                            padding="0",
                            border_radius="sm",
                            background=color,
                            on_click=DendrogramState.set_cluster_color(
                                DendrogramState.cluster_color_target_id, color
                            ),
                        )
                        for color in COLOR_PALETTE
                    ],
                    columns="5",
                    spacing="1",
                ),
                rx.button(
                    "Original",
                    size="1",
                    variant="soft",
                    on_click=DendrogramState.clear_cluster_color(
                        DendrogramState.cluster_color_target_id
                    ),
                ),
                spacing="2",
                align="start",
            ),
            width="100%",
            max_width="1100px",
            padding="0.75rem",
            border="1px solid var(--accent-a7)",
            border_radius="md",
            background="var(--accent-a2)",
        ),
    )


def _cluster_label_overlay(row: dict) -> rx.Component:
    """One C-label over the tree — HTML, never drawn inside Plotly."""
    return rx.box(
        row["text"],
        position="absolute",
        left=row["left"],
        bottom=row["bottom"],
        transform="translate(-50%, -100%)",
        z_index="2",
        color=row["color"],
        font_size=row["font_size"].to(str) + "px",
        font_weight="bold",
        line_height="1",
        user_select="none",
        cursor="pointer",
        pointer_events="auto",
        on_click=DendrogramState.open_cluster_color_picker(row["id"]),
    )


def _cluster_label_overlay_layer() -> rx.Component:
    """Visible C-labels centered above each cluster (shared height)."""
    return rx.box(
        rx.foreach(
            DendrogramState.cluster_label_overlays,
            _cluster_label_overlay,
        ),
        position="absolute",
        top="0",
        left="0",
        right="0",
        bottom="0",
        pointer_events="none",
        z_index="2",
    )


def _cluster_controls() -> rx.Component:
    return rx.vstack(
        rx.text(
            "Use Label to show or hide each cluster’s C-label on the tree, and "
            "set cluster colors (also used by color-by-cluster on the 3D plot).",
            size="1",
            color="gray",
        ),
        rx.hstack(
            rx.button(
                "Hide all labels",
                size="1",
                variant="soft",
                on_click=DendrogramState.clear_cluster_labels,
            ),
            spacing="2",
        ),
        rx.box(
            rx.vstack(
                rx.foreach(DendrogramState.cluster_rows, _cluster_row),
                spacing="1",
                width="100%",
            ),
            width="100%",
            max_height="12rem",
            overflow_y="auto",
            border="1px solid var(--gray-a6)",
            border_radius="md",
            padding="0.5rem",
        ),
        spacing="2",
        width="100%",
        align="start",
    )


def dendrogram_step() -> rx.Component:
    """Hierarchical clustering tree with live cut-height."""
    return rx.vstack(
        rx.cond(
            DendrogramState.has_tree,
            rx.vstack(
                rx.hstack(
                    rx.text("Cut height", size="2", white_space="nowrap"),
                    rx.input(
                        type="number",
                        value=DendrogramState.cut_height.to(str),
                        on_change=DendrogramState.set_cut_height,
                        min=0,
                        max=DendrogramState.max_height,
                        step=0.001,
                        width="8rem",
                    ),
                    rx.text(
                        "0 – " + DendrogramState.max_height.to(str),
                        size="1",
                        color="gray",
                        white_space="nowrap",
                    ),
                    align="center",
                    spacing="3",
                    flex_wrap="wrap",
                ),
                rx.hstack(
                    rx.badge(
                        DendrogramState.n_clusters.to(str) + " clusters",
                        variant="soft",
                    ),
                    rx.badge(
                        DendrogramState.n_documents.to(str) + " books",
                        variant="soft",
                    ),
                    spacing="2",
                ),
                width="100%",
                spacing="2",
            ),
        ),
        rx.text(DendrogramState.status_message, size="2", color="gray"),
        rx.text(ExportState.status_message, size="2", color="gray"),
        rx.cond(
            DendrogramState.has_tree,
            rx.vstack(
                rx.hstack(
                    plot_export_bar(kind="dendrogram"),
                    rx.spacer(),
                    _dendrogram_zoom_pad(),
                    width="100%",
                    align="center",
                    flex_wrap="wrap",
                    spacing="3",
                ),
                rx.box(
                    rx.box(
                        rx.plotly(
                            data=DendrogramState.figure,
                            on_click=DendrogramState.on_leaf_click,
                            width="100%",
                            # Epoch remounts on redraw to drop SVG orphans.
                            key=DendrogramState.linkage_method
                            + "-"
                            + DendrogramState.plot_mount_epoch.to(str),
                        ),
                        rx.cond(
                            DendrogramState.cluster_labels_visible,
                            _cluster_label_overlay_layer(),
                            rx.fragment(),
                        ),
                        position="relative",
                        width="100%",
                        min_width=DendrogramState.figure_min_width,
                    ),
                    id=plot_root_id("dendrogram"),
                    custom_attrs={
                        "data-dss-clabel-anns": DendrogramState.cluster_label_export_json,
                    },
                    width="100%",
                    border="1px solid var(--gray-a6)",
                    border_radius="md",
                    padding="0.5rem",
                    overflow_x="auto",
                    overflow_y="hidden",
                ),
                _cluster_color_picker(),
                _click_color_picker(),
                fold_panel(
                    "Legend",
                    plot_legend(DendrogramState.legend_rows),
                    value="legend",
                ),
                fold_panel(
                    "Custom coloring",
                    _cluster_controls(),
                    value="custom-coloring",
                ),
                save_plot_controls("dendrogram"),
                width="100%",
                spacing="2",
                align="start",
            ),
        ),
        spacing="4",
        width="100%",
        align="start",
    )
