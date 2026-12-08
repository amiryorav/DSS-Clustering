"""Run `reflex deploy` with httpx SSL verify disabled (corporate MITM workaround)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx


def _patch_httpx() -> None:
    def _wrap(fn):
        def inner(*args, **kwargs):
            kwargs["verify"] = False
            return fn(*args, **kwargs)

        return inner

    for name in (
        "get",
        "post",
        "put",
        "patch",
        "delete",
        "head",
        "options",
        "request",
    ):
        setattr(httpx, name, _wrap(getattr(httpx, name)))

    _client = httpx.Client

    class Client(_client):
        def __init__(self, *args, **kwargs):
            kwargs["verify"] = False
            super().__init__(*args, **kwargs)

    httpx.Client = Client  # type: ignore[misc, assignment]

    _async = httpx.AsyncClient

    class AsyncClient(_async):
        def __init__(self, *args, **kwargs):
            kwargs["verify"] = False
            super().__init__(*args, **kwargs)

    httpx.AsyncClient = AsyncClient  # type: ignore[misc, assignment]


def _skip_forced_cli_upgrade() -> None:
    """0.1.x exits when PyPI has a newer hosting CLI, before deploy starts."""
    import reflex_cli.v2.deployments as deployments

    deployments.check_version = lambda: None


def main() -> None:
    _patch_httpx()
    _skip_forced_cli_upgrade()
    from reflex.reflex import cli

    cli(args=sys.argv[1:], standalone_mode=False)


if __name__ == "__main__":
    main()
