"""
Load human-readable book labels from data/book_display_names.csv into
documents.display_name.

Works with both Postgres and SQLite (any SQLAlchemy DATABASE_URL).

Usage (from project root, venv active):

    python scripts/seed_display_names.py
    $env:DATABASE_URL = "sqlite:///data/local.sqlite"
    python scripts/seed_display_names.py

The CSV is the editable source of truth: fix a name there and re-run.
Books present in the DB but missing from the CSV keep display_name = NULL,
and the UI falls back to the raw `book` siglum.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = ROOT / "data" / "book_display_names.csv"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    p.add_argument("--db-url", default=None)
    return p.parse_args()


def load_display_name_pairs(csv_path: Path) -> list[tuple[str, str]]:
    """Read ``book,display_name`` rows from the CSV."""
    if not csv_path.is_file():
        sys.exit(f"CSV not found: {csv_path}")
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != ["book", "display_name"]:
            sys.exit(
                f"Expected header 'book,display_name', got: {reader.fieldnames}"
            )
        return [
            (row["book"].strip(), row["display_name"].strip())
            for row in reader
            if row.get("book", "").strip()
        ]


def apply_display_names(
    engine: Engine,
    pairs: list[tuple[str, str]],
) -> tuple[int, int, list[tuple[str, str]]]:
    """Update ``documents.display_name`` from ``(book, display_name)`` pairs.

    Returns ``(rows_matched, still_null, sample)``.
    """
    records = [{"book": book, "display_name": name} for book, name in pairs]
    with engine.begin() as conn:
        result = conn.execute(
            text(
                "UPDATE documents SET display_name = :display_name "
                "WHERE book = :book"
            ),
            records,
        )
        updated = int(result.rowcount or 0)
        (missing,) = conn.execute(
            text("SELECT COUNT(*) FROM documents WHERE display_name IS NULL")
        ).one()
        sample = list(
            conn.execute(
                text(
                    "SELECT book, display_name FROM documents "
                    "WHERE display_name IS NOT NULL "
                    "ORDER BY corpus, book LIMIT 5"
                )
            ).all()
        )
    return updated, int(missing), [(str(b), str(n)) for b, n in sample]


def seed_display_names(
    db_url: str,
    csv_path: Path = DEFAULT_CSV,
) -> tuple[int, int, list[tuple[str, str]]]:
    """Load the CSV and apply it to the database at ``db_url``."""
    pairs = load_display_name_pairs(csv_path)
    print(f"Loaded {len(pairs)} display names from {csv_path}")
    engine = create_engine(db_url)
    try:
        return apply_display_names(engine, pairs)
    finally:
        engine.dispose()


def main() -> None:
    args = parse_args()
    # Keep an already-set DATABASE_URL (e.g. sqlite for local) over .env Postgres.
    load_dotenv(ROOT / ".env", override=False)
    db_url = args.db_url or os.getenv("DATABASE_URL")
    if not db_url:
        sys.exit("DATABASE_URL is not set")

    updated, missing, sample = seed_display_names(db_url, args.csv)
    print(f"Rows updated: {updated}")
    print(f"Documents still without a display name: {missing}")
    print("Sample:")
    for book, name in sample:
        print(f"  {book} -> {name}")


if __name__ == "__main__":
    main()
