import reflex as rx

from dss_clustering.database_url import database_url

config = rx.Config(
    app_name="dss_clustering",
    db_url=database_url(),
    # Cloud Redis: default 10s lock expires while serializing 3D Plotly grids.
    redis_lock_expiration=120_000,
    redis_lock_warning_threshold=30_000,
    plugins=[
        rx.plugins.RadixThemesPlugin(
            theme=rx.theme(
                # "inherit" follows the color-mode toggle in the header instead of
                # pinning the app to light, so dark mode is actually reachable.
                appearance="inherit",
                accent_color="teal",
                gray_color="slate",
                radius="large",
                # Lift the whole type/spacing scale for a friendlier, less
                # dense "brochure" feel. Controls still need their own bumps
                # since many were pinned to size="1".
                scaling="110%",
            )
        ),
    ],
    disable_plugins=[
        rx.plugins.sitemap.SitemapPlugin,
    ],
)
