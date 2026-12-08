"""HTML color legend under the live 3D and dendrogram plots."""

from __future__ import annotations

import reflex as rx

from dss_clustering.pipeline.plot_legend import SYMBOL_LINE, SYMBOL_NONE


def _swatch(row) -> rx.Component:
    return rx.cond(
        row["symbol"] == SYMBOL_NONE,
        rx.box(width="0.85rem", height="0.85rem", flex_shrink="0"),
        rx.cond(
            row["symbol"] == SYMBOL_LINE,
            rx.box(
                width="1.1rem",
                height="0.2rem",
                background=row["color"],
                border_radius="sm",
                flex_shrink="0",
                opacity=rx.cond(row["dash"], "0.75", "1"),
            ),
            rx.box(
                width="0.75rem",
                height="0.75rem",
                border_radius="full",
                background=row["color"],
                border="1px solid var(--gray-a8)",
                flex_shrink="0",
            ),
        ),
    )


def _legend_row(row) -> rx.Component:
    return rx.cond(
        row["kind"] == "title",
        rx.text(row["title"], size="2", weight="bold", width="100%", padding_top="0.35rem"),
        rx.hstack(
            _swatch(row),
            rx.text(row["name"], size="1", weight="medium"),
            rx.cond(
                row["count_label"] != "",
                rx.text(row["count_label"], size="1", color="gray"),
            ),
            spacing="2",
            align="center",
            flex_wrap="wrap",
        ),
    )


def plot_legend(rows) -> rx.Component:
    """Compact legend for one live plot (flat rows from ``legend_display_rows``)."""
    return rx.cond(
        rows.length() > 0,
        rx.box(
            rx.vstack(
                rx.text("Legend", size="2", weight="bold", color="gray"),
                rx.vstack(
                    rx.foreach(rows, _legend_row),
                    spacing="2",
                    align="start",
                    width="100%",
                ),
                spacing="2",
                align="start",
                width="100%",
            ),
            width="100%",
            padding="0.75rem",
            border="1px solid var(--gray-a6)",
            border_radius="md",
            background="var(--gray-a2)",
        ),
    )
