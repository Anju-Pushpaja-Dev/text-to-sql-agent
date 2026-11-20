"""Phase 2 check: prove the read-only user can read and cannot write.

Run from the project root:
    python scripts/check_readonly.py
"""
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.append(str(Path(__file__).resolve().parents[1]))
from src.config import DATABASE_URL_READONLY, sqlalchemy_url  # noqa: E402

ATTACKS = {
    "INSERT": "INSERT INTO distribution_centers (id, name) VALUES (9999, 'hack')",
    "UPDATE": "UPDATE products SET cost = 0",
    "DELETE": "DELETE FROM order_items",
    "DROP": "DROP TABLE orders",
    "CREATE": "CREATE TABLE hack (id int)",
    "TRUNCATE": "TRUNCATE users",
}


def main() -> None:
    if not DATABASE_URL_READONLY:
        sys.exit("DATABASE_URL_READONLY is empty. Fill it in .env first.")
    engine = create_engine(sqlalchemy_url(DATABASE_URL_READONLY))

    with engine.connect() as conn:
        who = conn.execute(text("SELECT current_user")).scalar()
        count = conn.execute(text("SELECT COUNT(*) FROM orders")).scalar()
    print(f"Connected as: {who}")
    print(f"SELECT works: {count:,} orders\n")

    failures = 0
    for name, sql in ATTACKS.items():
        try:
            with engine.connect() as conn:
                # Try to switch the session back to read-write first. A real
                # attacker would. The GRANTs must still stop the write.
                conn.execute(text("SET default_transaction_read_only = off"))
                conn.commit()
                conn.execute(text(sql))
                conn.commit()
            print(f"{name:9} NOT BLOCKED  <-- problem")
            failures += 1
        except Exception as exc:  # noqa: BLE001
            reason = str(exc).splitlines()[0][:70]
            print(f"{name:9} blocked      ({reason})")

    if failures:
        sys.exit(f"\n{failures} write statement(s) got through. Re-check sql/01_readonly_role.sql.")
    print("\nAll write attempts were blocked by the database.")


if __name__ == "__main__":
    main()