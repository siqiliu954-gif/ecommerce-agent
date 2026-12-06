"""Add one fixed partial index. Stop Docker first; never rebuild the database."""
import argparse
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
INDEX_NAME = "idx_sales_country_date_cover"
INDEX_SQL = """CREATE INDEX idx_sales_country_date_cover
ON retail_raw(Country,InvoiceDate,InvoiceNo,Quantity,UnitPrice)
WHERE is_cancelled=0 AND Quantity>0 AND UnitPrice>0 AND InvoiceDate IS NOT NULL"""
CHECK_SQL = """SELECT country, COUNT(*), COUNT(DISTINCT invoice_no),
ROUND(SUM(sales_amount),2) FROM sales GROUP BY country ORDER BY country"""
PLAN_SQL = """SELECT COUNT(DISTINCT invoice_no) FROM sales
WHERE country='United Kingdom' AND invoice_date>='2011-10-01' AND invoice_date<'2011-11-01'"""


def optimize(db, apply=False):
    db = Path(db).resolve()
    if not db.is_file():
        raise ValueError("Database file does not exist; no empty database will be created")
    uri = db.as_uri()
    with closing(sqlite3.connect(uri + "?mode=ro", uri=True)) as source:
        existing = source.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (INDEX_NAME,)).fetchone()
        if existing:
            clean = lambda s: "".join(s.split()).lower().replace('"', '')
            if clean(existing[0]) != clean(INDEX_SQL):
                raise ValueError("An index with the same name has a different definition")
            print("Index already exists; database unchanged.")
            return {"changed": False}
        print("Current plan:", source.execute("EXPLAIN QUERY PLAN " + PLAN_SQL).fetchall())
        if not apply:
            print("Check only. Stop Docker, then run again with --apply to add the index.")
            return {"changed": False}
        folder = db.parent / "backups"
        folder.mkdir(exist_ok=True)
        backup = folder / ("before_index_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:8] + ".sqlite")
        with closing(sqlite3.connect(backup)) as dest:
            source.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Backup integrity check failed; source unchanged")
        print("Database backup:", backup)
    with closing(sqlite3.connect(uri + "?mode=rw", uri=True, timeout=10)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            before_count = conn.execute("SELECT COUNT(*) FROM retail_raw").fetchone()[0]
            before = conn.execute(CHECK_SQL).fetchall()
            conn.execute(INDEX_SQL)
            after = conn.execute(CHECK_SQL).fetchall()
            if before != after or before_count != conn.execute("SELECT COUNT(*) FROM retail_raw").fetchone()[0]:
                raise ValueError("Aggregate verification failed; rolling back index creation")
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Database integrity check failed; rolling back")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        print("Updated plan:", conn.execute("EXPLAIN QUERY PLAN " + PLAN_SQL).fetchall())
        print("Verified: original row count and per-country counts/orders/sales are unchanged.")
    return {"changed": True, "backup": str(backup)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    optimize(ROOT / "data/ecommerce.db", args.apply)


if __name__ == "__main__":
    main()
