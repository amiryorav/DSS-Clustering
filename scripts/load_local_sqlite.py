"""Load master_dataset.pkl into the local SQLite file.

Postgres ingest (``ingest_master_dataset.py``) stays as it is. This script
creates the app tables from the models, copies documents and lemma rows, and
fills ``n_nnn`` / ``n_lemma`` with the same rules as that ingest. It also
applies ``data/book_display_names.csv`` into ``documents.display_name``.

    .venv\\Scripts\\python.exe scripts\\load_local_sqlite.py
    .venv\\Scripts\\python.exe scripts\\load_local_sqlite.py --replace

Then start this process only (do not put the SQLite URL in ``.env``):

    $env:DATABASE_URL = "sqlite:///data/local.sqlite"
    .venv\\Scripts\\reflex.exe run --env prod --single-port
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "local.sqlite"
DEFAULT_PKL = ROOT / "master_dataset.pkl"
# Head revision. Stamped so Reflex does not replay Postgres-only migrations.
ALEMBIC_HEAD = "g7h8i9j0k1l2"

LEMMA_COLUMNS = (
    "document_id",
    "text_id",
    "verse_id",
    "form",
    "lemma",
    "clean_lemma",
    "row_type",
    "pos",
    "person",
    "gender",
    "number",
    "tense",
    "binyan",
    "state",
    "mood",
    "subtype",
)


def _ingest():
    path = ROOT / "scripts" / "ingest_master_dataset.py"
    spec = importlib.util.spec_from_file_location("ingest_master_dataset", path)
    if spec is None or spec.loader is None:
        sys.exit(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(f"sqlite:///{db_path.as_posix()}")


def _create_schema(engine: Engine) -> None:
    sys.path.insert(0, str(ROOT))
    from sqlmodel import SQLModel

    import dss_clustering.models  # noqa: F401  — register tables

    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS alembic_version "
            "(version_num VARCHAR(32) NOT NULL)"
        )
        conn.exec_driver_sql("DELETE FROM alembic_version")
        conn.execute(
            text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
            {"rev": ALEMBIC_HEAD},
        )


def _lemma_count(engine: Engine) -> int:
    with engine.connect() as conn:
        found = conn.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lemma_rows'"
        ).first()
        if found is None:
            return 0
        (n_rows,) = conn.exec_driver_sql("SELECT COUNT(*) FROM lemma_rows").one()
    return int(n_rows)


def _replace_corpus(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM lemma_rows")
        conn.exec_driver_sql("DELETE FROM documents")
        conn.exec_driver_sql(
            "DELETE FROM sqlite_sequence WHERE name IN ('lemma_rows', 'documents')"
        )


def _insert_documents(engine: Engine, df) -> dict[str, int]:
    docs = (
        df[["book", "corpus"]]
        .drop_duplicates(subset=["book"])
        .sort_values(["corpus", "book"])
    )
    dup_books = df.groupby("book")["corpus"].nunique()
    multi = dup_books[dup_books > 1]
    if len(multi):
        print(
            f"WARNING: {len(multi)} book labels span multiple corpora; "
            "documents.book is unique — using the first corpus seen."
        )
    records = [
        {"book": book, "corpus": corpus, "n_nnn": 0, "n_lemma": 0}
        for book, corpus in docs.itertuples(index=False, name=None)
    ]
    print(f"Inserting {len(records)} documents ...")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO documents (book, corpus, n_nnn, n_lemma) "
                "VALUES (:book, :corpus, :n_nnn, :n_lemma)"
            ),
            records,
        )
        rows = conn.exec_driver_sql("SELECT id, book FROM documents").all()
    return {book: int(doc_id) for doc_id, book in rows}


def _insert_rows(engine: Engine, df, book_to_id: dict[str, int], chunk_size: int) -> None:
    work = df.copy()
    work["document_id"] = work["book"].map(book_to_id)
    if work["document_id"].isna().any():
        missing = work.loc[work["document_id"].isna(), "book"].unique()[:20]
        sys.exit(f"Unmapped books (no document_id): {list(missing)}")
    work["document_id"] = work["document_id"].astype(int)

    columns = list(LEMMA_COLUMNS)
    placeholders = ", ".join("?" for _ in columns)
    sql = f"INSERT INTO lemma_rows ({', '.join(columns)}) VALUES ({placeholders})"
    total = len(work)
    print(f"Inserting {total} lemma_rows in chunks of {chunk_size} ...")

    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=OFF")
        for start in range(0, total, chunk_size):
            chunk = work.iloc[start : start + chunk_size][columns]
            chunk = chunk.astype(object).where(chunk.notna(), None)
            values = list(chunk.itertuples(index=False, name=None))
            cur.executemany(sql, values)
            raw.commit()
            end = min(start + chunk_size, total)
            print(f"  {end}/{total} rows")
    finally:
        raw.close()


def _refresh_counts(engine: Engine, df) -> None:
    """Same eligibility rules as the Postgres ingest's count update."""
    print("Refreshing documents.n_nnn / n_lemma ...")
    nnn = df["row_type"] == "NNN"
    lemma = df["clean_lemma"].fillna("").astype(str).str.strip()
    has_lemma = nnn & lemma.ne("") & lemma.str.lower().ne("nan")
    counts = df[["book"]].copy()
    counts["n_nnn"] = nnn.astype(int)
    counts["n_lemma"] = has_lemma.astype(int)
    totals = counts.groupby("book", as_index=False)[["n_nnn", "n_lemma"]].sum()
    records = totals.to_dict(orient="records")
    with engine.begin() as conn:
        conn.execute(text("UPDATE documents SET n_nnn = 0, n_lemma = 0"))
        conn.execute(
            text(
                "UPDATE documents SET n_nnn = :n_nnn, n_lemma = :n_lemma "
                "WHERE book = :book"
            ),
            records,
        )


def _verify(engine: Engine, df) -> None:
    with engine.connect() as conn:
        (n_docs,) = conn.exec_driver_sql("SELECT COUNT(*) FROM documents").one()
        (n_rows,) = conn.exec_driver_sql("SELECT COUNT(*) FROM lemma_rows").one()
        (n_nnn,) = conn.exec_driver_sql(
            "SELECT COUNT(*) FROM lemma_rows WHERE row_type = 'NNN'"
        ).one()
        (sum_nnn, sum_lemma) = conn.exec_driver_sql(
            "SELECT COALESCE(SUM(n_nnn), 0), COALESCE(SUM(n_lemma), 0) FROM documents"
        ).one()
    print("\nVerification")
    print(f"  documents: {n_docs}")
    print(f"  lemma_rows: {n_rows} (pkl had {len(df)})")
    print(f"  row_type=NNN: {n_nnn} (documents.n_nnn sum {sum_nnn})")
    print(f"  documents.n_lemma sum: {sum_lemma}")
    if int(n_rows) != len(df):
        sys.exit(f"Row count mismatch: DB={n_rows} pkl={len(df)}")
    if int(sum_nnn) != int(n_nnn):
        sys.exit(f"n_nnn mismatch: sum={sum_nnn} rows={n_nnn}")


def _seed_display_names(engine: Engine) -> None:
    """Apply data/book_display_names.csv (same source as Postgres)."""
    path = ROOT / "scripts" / "seed_display_names.py"
    spec = importlib.util.spec_from_file_location("seed_display_names", path)
    if spec is None or spec.loader is None:
        sys.exit(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pairs = module.load_display_name_pairs(module.DEFAULT_CSV)
    print(f"\nSeeding {len(pairs)} display names from {module.DEFAULT_CSV} ...")
    updated, missing, sample = module.apply_display_names(engine, pairs)
    print(f"  Rows updated: {updated}")
    print(f"  Documents still without a display name: {missing}")
    for book, name in sample:
        print(f"  {book} -> {name}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pkl", type=Path, default=DEFAULT_PKL)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Delete documents and lemma rows already in the file, then reload.",
    )
    parser.add_argument("--chunk-size", type=int, default=20_000)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ingest = _ingest()
    df = ingest.prepare_frame(ingest.load_dataframe(args.pkl))
    engine = _engine(args.db)
    _create_schema(engine)
    existing = _lemma_count(engine)
    if existing and not args.replace:
        sys.exit(
            f"{args.db} already has {existing} lemma rows. "
            "Re-run with --replace to reload."
        )
    if args.replace and existing:
        print(f"Clearing {existing} lemma rows ...")
        _replace_corpus(engine)
    book_to_id = _insert_documents(engine, df)
    _insert_rows(engine, df, book_to_id, chunk_size=args.chunk_size)
    _refresh_counts(engine, df)
    _verify(engine, df)
    _seed_display_names(engine)
    print(f"\nLocal database ready: {args.db}")


if __name__ == "__main__":
    main()
