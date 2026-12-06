import json
from pathlib import Path

import pandas as pd


# 自动定位 D 盘项目目录
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = PROJECT_ROOT / "data" / "raw" / "Online Retail.xlsx"
REPORT_DIR = PROJECT_ROOT / "reports"


def main():
    if not DATA_FILE.exists():
        raise FileNotFoundError(f"找不到数据文件：{DATA_FILE}")

    print("正在读取数据，请稍候……")
    df = pd.read_excel(DATA_FILE)

    required_columns = [
        "InvoiceNo", "StockCode", "Description", "Quantity",
        "InvoiceDate", "UnitPrice", "CustomerID", "Country",
    ]
    missing_columns = sorted(set(required_columns) - set(df.columns))
    if missing_columns:
        raise ValueError(f"缺少必要字段：{missing_columns}")

    invoice = df["InvoiceNo"].astype("string").str.strip()
    cancelled = invoice.str.upper().str.startswith("C", na=False)

    quantity = pd.to_numeric(df["Quantity"], errors="coerce")
    price = pd.to_numeric(df["UnitPrice"], errors="coerce")
    dates = pd.to_datetime(df["InvoiceDate"], errors="coerce")

    report = {
        "总明细行数": len(df),
        "字段数量": len(df.columns),
        "订单号去重数量_含取消": int(invoice.nunique()),
        "日期起点": str(dates.min()),
        "日期终点": str(dates.max()),
        "各字段缺失数量": {
            column: int(count)
            for column, count in df.isna().sum().items()
        },
        "完全重复行数_不含首次出现": int(df.duplicated().sum()),
        "取消交易明细行数": int(cancelled.sum()),
        "数量为负的明细行数": int((quantity < 0).sum()),
        "数量为零的明细行数": int((quantity == 0).sum()),
        "单价为负的明细行数": int((price < 0).sum()),
        "单价为零的明细行数": int((price == 0).sum()),
        "非取消但数量为负的明细行数": int(
            ((~cancelled) & (quantity < 0)).sum()
        ),
        "数量缺失或无法解析的行数": int(quantity.isna().sum()),
        "单价缺失或无法解析的行数": int(price.isna().sum()),
        "日期缺失或无法解析的行数": int(dates.isna().sum()),
    }

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_file = REPORT_DIR / "data_quality.json"
    report_text = json.dumps(report, ensure_ascii=False, indent=2)
    report_file.write_text(report_text, encoding="utf-8")

    print(report_text)
    print(f"\n报告已保存：{report_file}")
    print("本次仅检查，未修改原始数据。")


if __name__ == "__main__":
    main()