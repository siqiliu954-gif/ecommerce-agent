import json
import sqlite3
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_FILE = PROJECT_ROOT / "data" / "ecommerce.db"


def query_database(sql, params=(), max_rows=200, timeout_seconds=5):
    """只读查询，返回字段、数据、截断标记或错误信息。"""
    if not DB_FILE.exists():
        return {"ok": False, "error_kind": "database_not_found", "retryable": False, "error": f"数据库不存在：{DB_FILE}"}

    if not 1 <= max_rows <= 1000:
        return {"ok": False, "error_kind": "invalid_argument", "retryable": False, "error": "max_rows 必须在 1～1000 之间"}

    if timeout_seconds <= 0:
        return {"ok": False, "error_kind": "invalid_argument", "retryable": False, "error": "超时时间必须大于 0"}

    started = time.monotonic()
    deadline = started + timeout_seconds
    conn = None

    try:
        # mode=ro：只读打开，路径错误时不会创建空数据库
        uri = DB_FILE.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=min(1, timeout_seconds))
        conn.execute("PRAGMA query_only = ON")

        # 定期检查执行时间，超时则中断查询
        conn.set_progress_handler(
            lambda: int(time.monotonic() > deadline),
            1000,
        )

        cursor = conn.execute(sql, params)
        if cursor.description is None:
            raise ValueError("查询没有返回数据表")

        columns = [item[0] for item in cursor.description]

        # 多取一行，用于判断是否截断
        rows = cursor.fetchmany(max_rows + 1)
        truncated = len(rows) > max_rows
        rows = rows[:max_rows]

        return {
            "ok": True,
            "columns": columns,
            "rows": [list(row) for row in rows],
            "returned_rows": len(rows),
            "truncated": truncated,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }

    except (sqlite3.Error, ValueError) as exc:
        code = getattr(exc, "sqlite_errorcode", 0) or 0
        base_code = code & 0xff
        if base_code == sqlite3.SQLITE_INTERRUPT and time.monotonic() >= deadline:
            kind, retryable = "query_timeout", True
        elif base_code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            kind, retryable = "database_busy", True
        elif base_code == sqlite3.SQLITE_ERROR or isinstance(exc, ValueError):
            kind, retryable = "sql_error", False
        else:
            kind, retryable = "database_error", False
        return {
            "ok": False, "error": str(exc), "error_kind": kind,
            "retryable": retryable,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }

    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    # 示例：查询 2011 年 10 月销售额最高的五个国家
    sql = """
        SELECT
            country,
            COUNT(DISTINCT invoice_no) AS order_count,
            ROUND(SUM(sales_amount), 2) AS sales_amount
        FROM sales
        WHERE invoice_date >= ?
          AND invoice_date < ?
        GROUP BY country
        ORDER BY sales_amount DESC
        LIMIT 5
    """

    result = query_database(
        sql,
        params=("2011-10-01", "2011-11-01"),
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))