"""Name box and Save button for storing a plot in the local SQLite database."""

from __future__ import annotations

import reflex as rx

from dss_clustering.states.app_env_state import AppEnvState
from dss_clustering.states.saved_plot_state import MAX_NAME_LENGTH, SavedPlotState


def save_plot_controls(kind: str) -> rx.Component:
    """Controls for ``kind`` = ``"3d"`` or ``"dendrogram"``. Hidden off SQLite."""
    is_3d = kind == "3d"
    name = SavedPlotState.name_3d if is_3d else SavedPlotState.name_tree
    status = SavedPlotState.status_3d if is_3d else SavedPlotState.status_tree
    ok = SavedPlotState.status_3d_ok if is_3d else SavedPlotState.status_tree_ok
    on_change = SavedPlotState.set_name_3d if is_3d else SavedPlotState.set_name_tree
    on_save = SavedPlotState.save_3d_plot if is_3d else SavedPlotState.save_tree_plot
    noun = "3D plot" if is_3d else "dendrogram"
    return rx.cond(
        AppEnvState.is_local_sqlite,
        rx.vstack(
            rx.hstack(
                rx.input(
                    value=name,
                    on_change=on_change,
                    placeholder=f"Name this {noun}",
                    max_length=MAX_NAME_LENGTH,
                    aria_label=f"Saved {noun} name",
                    width="16rem",
                    size="2",
                ),
                rx.button(
                    "Save plot",
                    on_click=on_save,
                    size="2",
                    variant="soft",
                    aria_label=f"Save {noun} to the local database",
                ),
                rx.text(
                    "Saved to the local database with all points and settings.",
                    size="1",
                    color="gray",
                ),
                spacing="3",
                align="center",
                flex_wrap="wrap",
            ),
            rx.cond(
                status != "",
                rx.text(
                    status,
                    size="2",
                    color=rx.cond(ok, "var(--green-11)", "var(--red-11)"),
                ),
            ),
            spacing="1",
            align="start",
            width="100%",
        ),
        rx.fragment(),
    )


def save_plot_grid_hint() -> rx.Component:
    """Shown in 4-view mode: only the single view can be saved."""
    return rx.cond(
        AppEnvState.is_local_sqlite,
        rx.text(
            "To save a 3D plot, switch to Single view.",
            size="1",
            color="gray",
        ),
        rx.fragment(),
    )
