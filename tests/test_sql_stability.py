import importlib.util
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts")]
import query_database as database
from agent_tools import AgentTools
from optimize_database import optimize

SQL = "SELECT COUNT(DISTINCT invoice_no) FROM sales WHERE country='United Kingdom'"


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "test.db"
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("CREATE TABLE retail_raw(source_row,Country,InvoiceDate,InvoiceNo,Quantity,UnitPrice,is_cancelled)")
            c.executemany("INSERT INTO retail_raw VALUES(?,?,?,?,?,?,?)", [
                (1, "United Kingdom", "2011-10-01", "1", 2, 3.0, 0),
                (2, "France", "2011-10-01", "2", 1, 5.0, 0),
                (3, "France", "2011-10-01", "C3", -1, 5.0, 1)])
            c.execute("CREATE VIEW sales AS SELECT Country AS country, InvoiceDate AS invoice_date, InvoiceNo AS invoice_no, Quantity*UnitPrice AS sales_amount FROM retail_raw WHERE is_cancelled=0 AND Quantity>0 AND UnitPrice>0 AND InvoiceDate IS NOT NULL")
        self.override = patch.object(database, "DB_FILE", self.db)
        self.override.start()

    def tearDown(self):
        self.override.stop()
        self.temp.cleanup()

    def test_real_scalar_and_read_only(self):
        self.assertEqual(database.query_database(SQL)["rows"], [[1]])
        self.assertFalse(database.query_database("DELETE FROM retail_raw")["ok"])
        self.assertEqual(database.query_database("SELECT COUNT(*) FROM retail_raw")["rows"], [[3]])

    def test_bad_column_needs_correction(self):
        result = database.query_database("SELECT absent_column FROM sales")
        self.assertEqual(result["error_kind"], "sql_error")
        self.assertFalse(result["retryable"])

    def test_actual_progress_timeout(self):
        q = "WITH RECURSIVE t(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM t WHERE x<10000000) SELECT SUM(x) FROM t"
        result = database.query_database(q, timeout_seconds=0.001)
        self.assertEqual(result["error_kind"], "query_timeout")
        self.assertTrue(result["retryable"])

    def test_index_migration_is_backed_up_and_idempotent(self):
        first = optimize(self.db, apply=True)
        self.assertTrue(first["changed"])
        self.assertTrue(Path(first["backup"]).is_file())
        self.assertEqual(database.query_database(SQL)["rows"], [[1]])
        self.assertFalse(optimize(self.db, apply=True)["changed"])
        with closing(sqlite3.connect(first["backup"])) as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM retail_raw").fetchone()[0], 3)
            self.assertFalse(c.execute("SELECT name FROM sqlite_master WHERE name='idx_sales_country_date_cover'").fetchone())

    def test_check_only_does_not_create_index(self):
        self.assertFalse(optimize(self.db, apply=False)["changed"])
        self.assertFalse((self.db.parent / "backups").exists())


class RetryTests(unittest.TestCase):
    def test_timeout_gets_only_one_retry(self):
        tools = AgentTools()
        failure = {"ok": False, "error_kind": "query_timeout", "retryable": True}
        with patch.object(database, "query_database", return_value=failure) as call:
            self.assertEqual(tools.query_sales(SQL)["error_kind"], "query_timeout")
            self.assertEqual(tools.query_sales(SQL + " /* retry */")["error_kind"], "query_timeout")
            self.assertEqual(tools.query_sales(SQL)["error_kind"], "repeat_blocked")
            self.assertEqual(call.call_count, 2)

    def test_sql_error_blocks_unchanged_query_but_allows_correction(self):
        tools = AgentTools()
        with patch.object(database, "query_database", return_value={"ok": False, "error_kind": "sql_error", "retryable": False}) as call:
            tools.query_sales("SELECT absent_column FROM sales")
            self.assertEqual(tools.query_sales("SELECT absent_column FROM sales")["error_kind"], "repeat_blocked")
            tools.query_sales(SQL)
            self.assertEqual(call.call_count, 2)

    def test_retry_state_is_scoped_to_each_task(self):
        with patch.object(database, "query_database", return_value={"ok": False, "error_kind": "database_busy", "retryable": True}) as call:
            a = AgentTools()
            a.query_sales(SQL)
            a.query_sales(SQL)
            self.assertEqual(a.query_sales(SQL)["error_kind"], "repeat_blocked")
            b = AgentTools()
            self.assertEqual(b.query_sales(SQL)["error_kind"], "database_busy")
            self.assertEqual(call.call_count, 3)


if __name__ == "__main__":
    unittest.main()
