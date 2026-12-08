"""Header button and popup for browsing saved plots (local SQLite only)."""

from __future__ import annotations

import reflex as rx

from dss_clustering.pipeline.plot_snapshot import KIND_3D, KIND_DENDROGRAM
from dss_clustering.states.app_env_state import AppEnvState
from dss_clustering.states.saved_plot_manager_state import (
    FILTER_ALL,
    SavedPlotManagerState,
)

State = SavedPlotManagerState

_PREVIEW_CONFIG = {
    "scrollZoom": True,
    "displaylogo": False,
    "displayModeBar": False,
    "responsive": True,
}


def saved_plots_button() -> rx.Component:
    """Header button. Present only when the backend runs on the SQLite file."""
    return rx.cond(
        AppEnvState.is_local_sqlite,
        rx.button(
            "Saved plots",
            size="2",
            variant="soft",
            color_scheme="amber",
            aria_label="Open saved plots",
            on_click=State.open_manager,
        ),
        rx.fragment(),
    )


def _delete_controls(plot: dict) -> rx.Component:
    return rx.cond(
        State.pending_delete_id == plot["id"],
        rx.hstack(
            rx.button(
                "Confirm",
                size="1",
                color_scheme="red",
                aria_label="Confirm delete",
                on_click=State.confirm_delete(plot["id"]),
            ),
            rx.button(
                "Cancel",
                size="1",
                variant="soft",
                color_scheme="gray",
                on_click=State.cancel_delete,
            ),
            spacing="1",
        ),
        rx.button(
            "Delete",
            size="1",
            variant="soft",
            color_scheme="red",
            aria_label="Delete saved plot",
            on_click=State.ask_delete(plot["id"]),
        ),
    )


def _plot_row(plot: dict) -> rx.Component:
    selected = State.selected_id == plot["id"]
    return rx.box(
        rx.vstack(
            rx.hstack(
                rx.text(
                    plot["name"],
                    weight="bold",
                    size="2",
                    overflow="hidden",
                    text_overflow="ellipsis",
                    white_space="nowrap",
                ),
                rx.spacer(),
                rx.badge(
                    rx.cond(plot["kind"] == KIND_3D, "3D", "Tree"),
                    variant="soft",
                    color_scheme=rx.cond(plot["kind"] == KIND_3D, "blue", "green"),
                ),
                width="100%",
                align="center",
            ),
            rx.text(
                plot["n_items"].to(str) + " books · " + plot["created_at"].to(str),
                size="1",
                color="gray",
            ),
            rx.hstack(
                rx.button(
                    "View",
                    size="1",
                    variant=rx.cond(selected, "solid", "soft"),
                    aria_label="Preview saved plot",
                    on_click=State.preview_plot(plot["id"]),
                ),
                _delete_controls(plot),
                spacing="2",
            ),
            spacing="1",
            align="start",
            width="100%",
        ),
        padding="0.6rem",
        width="100%",
        border_radius="md",
        border=rx.cond(
            selected, "1px solid var(--amber-9)", "1px solid var(--gray-a6)"
        ),
        background=rx.cond(selected, "var(--amber-a3)", "transparent"),
    )


def _list_panel() -> rx.Component:
    return rx.vstack(
        rx.segmented_control.root(
            rx.segmented_control.item("All", value=FILTER_ALL),
            rx.segmented_control.item("3D", value=KIND_3D),
            rx.segmented_control.item("Tree", value=KIND_DENDROGRAM),
            value=State.kind_filter,
            on_change=State.set_kind_filter,
            size="1",
        ),
        rx.cond(
            State.visible_plots.length() > 0,
            rx.vstack(
                rx.foreach(State.visible_plots, _plot_row),
                spacing="2",
                width="100%",
                max_height="60vh",
                overflow_y="auto",
            ),
            rx.text(
                rx.cond(
                    State.plots.length() > 0,
                    "No saved plots of this kind.",
                    "Nothing saved yet. Use Save plot under the 3D map or the tree.",
                ),
                size="2",
                color="gray",
            ),
        ),
        spacing="3",
        align="start",
        width="20rem",
        flex_shrink="0",
    )


def _preview_figure() -> rx.Component:
    return rx.cond(
        State.preview_kind == KIND_3D,
        rx.plotly(
            data=State.preview_figure,
            config=_PREVIEW_CONFIG,
            width="100%",
            key=State.selected_id.to(str),
        ),
        rx.box(
            rx.box(
                rx.plotly(
                    data=State.preview_figure,
                    config=_PREVIEW_CONFIG,
                    width="100%",
                    key=State.selected_id.to(str),
                ),
                width="100%",
                min_width=State.preview_min_width,
            ),
            width="100%",
            # Capped height keeps the horizontal scrollbar at the bottom of the
            # visible area instead of far below a tall figure.
            max_height="62vh",
            overflow="auto",
        ),
    )


def _preview_panel() -> rx.Component:
    return rx.box(
        rx.cond(
            State.has_preview,
            rx.vstack(
                rx.heading(State.preview_name, size="4"),
                rx.hstack(
                    rx.foreach(
                        State.preview_lines,
                        lambda line: rx.badge(line, variant="soft", color_scheme="gray"),
                    ),
                    spacing="2",
                    flex_wrap="wrap",
                ),
                rx.text(
                    "Read-only preview of the saved snapshot. Your live plots are not changed.",
                    size="1",
                    color="gray",
                ),
                rx.cond(
                    State.preview_error != "",
                    rx.text(State.preview_error, size="2", color="var(--red-11)"),
                    rx.box(
                        _preview_figure(),
                        width="100%",
                        border="1px solid var(--gray-a6)",
                        border_radius="md",
                        padding="0.5rem",
                        overflow="hidden",
                    ),
                ),
                spacing="2",
                align="start",
                width="100%",
            ),
            rx.text(
                "Choose View on a saved plot to preview it here.",
                size="2",
                color="gray",
            ),
        ),
        flex="1",
        min_width="0",
    )


def saved_plots_dialog() -> rx.Component:
    """The popup. Mounted once in the page shell; hidden off SQLite at runtime."""
    return rx.cond(
        AppEnvState.is_local_sqlite,
        rx.dialog.root(
            rx.dialog.content(
                rx.hstack(
                    rx.dialog.title("Saved plots", margin="0"),
                    rx.spacer(),
                    rx.dialog.close(
                        rx.button(
                            "Close",
                            size="2",
                            variant="soft",
                            color_scheme="gray",
                        )
                    ),
                    width="100%",
                    align="center",
                ),
                rx.cond(
                    State.status_message != "",
                    rx.text(State.status_message, size="2", color="gray"),
                ),
                rx.flex(
                    _list_panel(),
                    _preview_panel(),
                    gap="4",
                    direction=rx.breakpoints(initial="column", md="row"),
                    width="100%",
                    margin_top="0.75rem",
                ),
                max_width="1200px",
                width="95vw",
                max_height="90vh",
                overflow_y="auto",
            ),
            open=State.is_open,
            on_open_change=State.set_open,
        ),
        rx.fragment(),
    )
