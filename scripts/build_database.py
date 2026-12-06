import sqlite3
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = PROJECT_ROOT / "data" / "raw" / "Online Retail.xlsx"
DB_FILE = PROJECT_ROOT / "data" / "ecommerce.db"


def main():
    if not DATA_FILE.exists():
        raise FileNotFoundError(f"找不到数据文件：{DATA_FILE}")

    # 避免误覆盖已有数据库
    if DB_FILE.exists():
        print(f"数据库已存在：{DB_FILE}")
        print("本次未修改数据库。")
        return

    print("正在读取 Excel……")
    df = pd.read_excel(
        DATA_FILE,
        dtype={
            "InvoiceNo": "string",
            "StockCode": "string",
            "CustomerID": "string",
        },
    )

    # 原始记录全部保留；Excel 第 1 行是表头
    df.insert(0, "source_row", range(2, len(df) + 2))

    original_columns = [
        "InvoiceNo", "StockCode", "Description", "Quantity",
        "InvoiceDate", "UnitPrice", "CustomerID", "Country",
    ]

    # 标记重复记录，不删除
    df["is_duplicate"] = (
        df.duplicated(subset=original_columns).astype(int)
    )

    # 标记取消交易，不删除
    df["is_cancelled"] = (
        df["InvoiceNo"]
        .str.strip()
        .str.upper()
        .str.startswith("C", na=False)
        .astype(int)
    )

    print("正在创建数据库并导入数据……")

    with sqlite3.connect(DB_FILE) as conn:
        df.to_sql(
            "retail_raw",
            conn,
            index=False,
            if_exists="fail",
            chunksize=5000,
        )

        conn.executescript("""
            CREATE UNIQUE INDEX idx_source_row
            ON retail_raw(source_row);

            CREATE INDEX idx_invoice_date
            ON retail_raw(InvoiceDate);

            CREATE INDEX idx_invoice_no
            ON retail_raw(InvoiceNo);

            CREATE INDEX idx_country
            ON retail_raw(Country);

            CREATE INDEX idx_sales_country_date_cover
            ON retail_raw(Country,InvoiceDate,InvoiceNo,Quantity,UnitPrice)
            WHERE is_cancelled=0 AND Quantity>0 AND UnitPrice>0 AND InvoiceDate IS NOT NULL;

            CREATE VIEW sales AS
            SELECT
                source_row,
                InvoiceNo AS invoice_no,
                StockCode AS stock_code,
                Description AS description,
                Quantity AS quantity,
                InvoiceDate AS invoice_date,
                UnitPrice AS unit_price,
                CustomerID AS customer_id,
                Country AS country,
                Quantity * UnitPrice AS sales_amount,
                is_duplicate
            FROM retail_raw
            WHERE is_cancelled = 0
              AND Quantity > 0
              AND UnitPrice > 0
              AND InvoiceDate IS NOT NULL;
        """)

        raw_count = conn.execute(
            "SELECT COUNT(*) FROM retail_raw"
        ).fetchone()[0]

        sales_count = conn.execute(
            "SELECT COUNT(*) FROM sales"
        ).fetchone()[0]

        if raw_count != len(df):
            raise RuntimeError("导入行数与源数据不一致")

        print(f"\n原始明细：{raw_count} 行")
        print(f"正向销售明细：{sales_count} 行")

        monthly = pd.read_sql_query("""
            SELECT
                strftime('%Y-%m', invoice_date) AS month,
                COUNT(DISTINCT invoice_no) AS order_count,
                ROUND(SUM(sales_amount), 2) AS sales_amount
            FROM sales
            GROUP BY month
            ORDER BY month
        """, conn)

        print("\n每月正向销售统计（金额单位：英镑）：")
        print(monthly.to_string(index=False))

    print(f"\n数据库已创建：{DB_FILE}")
    print("原始 Excel 未修改。")


if __name__ == "__main__":
    main()