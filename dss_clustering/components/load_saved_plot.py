"""Bar above the analysis: pick a saved plot and load all of its settings."""

from __future__ import annotations

import reflex as rx

from dss_clustering.states.app_env_state import AppEnvState
from dss_clustering.states.saved_plot_loader_state import SavedPlotLoaderState
from dss_clustering.styles import ACCENT, MAX_CONTENT

State = SavedPlotLoaderState


def load_saved_plot_bar() -> rx.Component:
    """Drop-down plus Load and run. Hidden off SQLite at runtime."""
    return rx.cond(
        AppEnvState.is_local_sqlite,
        rx.box(
            rx.vstack(
                rx.hstack(
                    rx.text("Load settings from a saved plot", weight="bold", size="2"),
                    rx.select.root(
                        rx.select.trigger(
                            placeholder="Choose a saved plot",
                            aria_label="Saved plot to load",
                            min_width="18rem",
                        ),
                        rx.select.content(
                            rx.foreach(
                                State.options,
                                lambda option: rx.select.item(
                                    option["label"], value=option["value"]
                                ),
                            ),
                        ),
                        value=State.selected_id,
                        on_change=State.select_plot,
                        on_open_change=State.on_open_change,
                        size="2",
                    ),
                    rx.button(
                        "Load and run",
                        size="2",
                        color_scheme=ACCENT,
                        disabled=~State.can_load,
                        loading=State.is_loading,
                        aria_label="Load the chosen saved plot and run the analysis",
                        on_click=State.load_and_run,
                    ),
                    spacing="3",
                    align="center",
                    flex_wrap="wrap",
                ),
                rx.text(
                    "Restores the books, features, settings, colors and labels from "
                    "that plot, then runs the analysis. It replaces what is set now.",
                    size="1",
                    color="gray",
                ),
                rx.cond(
                    State.status_message != "",
                    rx.text(State.status_message, size="2", color="gray"),
                ),
                spacing="2",
                align="start",
                width="100%",
                max_width=MAX_CONTENT,
                margin_x="auto",
            ),
            width="100%",
            padding_x="1.5rem",
            padding_y="1rem",
            border_bottom="1px solid var(--gray-a6)",
            on_mount=State.refresh_list,
        ),
        rx.fragment(),
    )
