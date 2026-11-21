"""Phase 1: load the theLook CSV files into Postgres.

Run from the project root:
    python scripts/load_data.py

Uses the ADMIN connection. The agent never uses this connection.
"""
import io
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

sys.path.append(str(Path(__file__).resolve().parents[1]))
from src.config import DATABASE_URL_ADMIN, sqlalchemy_url  # noqa: E402

DATA_DIR = Path("data")

# table name -> primary key column. "events" is skipped on purpose.
TABLES = {
    "distribution_centers": "id",
    "products": "id",
    "users": "id",
    "orders": "order_id",
    "order_items": "id",
    "inventory_items": "id",
}

# Columns we join or filter on often. Indexes keep those queries fast.
INDEXES = {
    "orders": ["user_id", "created_at"],
    "order_items": ["order_id", "user_id", "product_id", "inventory_item_id", "created_at"],
    "inventory_items": ["product_id"],
    "products": ["distribution_center_id"],
}


def read_csv(table: str) -> pd.DataFrame:
    path = DATA_DIR / f"{table}.csv"
    if not path.exists():
        sys.exit(f"Missing file: {path}. Download the CSVs from Kaggle into data/.")
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    # Every timestamp column in theLook ends with "_at".
    for col in df.columns:
        if col.endswith("_at"):
            cleaned = df[col].astype("string").str.replace(" UTC", "+00:00", regex=False)
            df[col] = pd.to_datetime(cleaned, utc=True, errors="coerce", format="mixed")
    return df


def load_table(engine, table: str, pk: str) -> int:
    df = read_csv(table)

    # 1. Create an empty table with the right column types.
    df.head(0).to_sql(table, engine, if_exists="replace", index=False)

    # 2. Bulk-load with COPY. Much faster than row-by-row INSERTs.
    buffer = io.StringIO()
    df.to_csv(buffer, index=False, header=False)
    buffer.seek(0)
    columns = ", ".join(f'"{c}"' for c in df.columns)
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cur:
            with cur.copy(f'COPY "{table}" ({columns}) FROM STDIN WITH (FORMAT csv)') as copy:
                while chunk := buffer.read(1 << 20):
                    copy.write(chunk)
        raw.commit()
    finally:
        raw.close()

    # 3. Primary key and indexes.
    with engine.begin() as conn:
        conn.execute(text(f'ALTER TABLE "{table}" ADD PRIMARY KEY ("{pk}")'))
        for col in INDEXES.get(table, []):
            if col in df.columns:
                conn.execute(text(f'CREATE INDEX ON "{table}" ("{col}")'))
    return len(df)


def main() -> None:
    if not DATABASE_URL_ADMIN:
        sys.exit("DATABASE_URL_ADMIN is empty. Fill it in .env first.")
    engine = create_engine(sqlalchemy_url(DATABASE_URL_ADMIN))

    for table, pk in TABLES.items():
        rows = load_table(engine, table, pk)
        print(f"{table:22} {rows:>9,} rows")

    with engine.connect() as conn:
        first, last = conn.execute(
            text("SELECT MIN(created_at)::date, MAX(created_at)::date FROM orders")
        ).one()
    print(f"\nOrders run from {first} to {last}.")
    print(f"Put this in .env:  REFERENCE_DATE={last}")


if __name__ == "__main__":
    main()