"""Tools for the terminal Agent; reuse the project's guarded SQL execution."""
import json
from decimal import Decimal


def spec(name, description, properties, required):
    return {"type": "function", "function": {"name": name,
        "description": description, "parameters": {"type": "object",
        "properties": properties, "required": required, "additionalProperties": False}}}


TOOLS = [
    spec("describe_sales", "查看可查询字段、数据范围和固定业务限制。", {}, []),
    spec("search_business_rules", "检索指标公式和业务规则，返回可引用的来源编号。",
         {"query": {"type": "string"}}, ["query"]),
    spec("query_sales", "执行只读 sales SELECT 查询，返回 query_id 和真实数据库结果。",
         {"sql": {"type": "string"}}, ["sql"]),
    spec("compare_results", "对两个同口径的单行单数值查询结果计算差额和增长率。",
         {"baseline_query_id": {"type": "string"}, "current_query_id": {"type": "string"}},
         ["baseline_query_id", "current_query_id"]),
]


class AgentTools:
    def __init__(self):
        self.results = {}
        self.deadline = None
        self.query_failures = {}

    def call(self, name, arguments):
        definition = next((t["function"] for t in TOOLS if t["function"]["name"] == name), None)
        if definition is None:
            raise ValueError("未知工具")
        expected = set(definition["parameters"]["required"])
        if not isinstance(arguments, dict) or set(arguments) != expected:
            raise ValueError("工具参数字段错误")
        if any(not isinstance(v, str) or not v.strip() for v in arguments.values()):
            raise ValueError("参数必须为非空字符串")
        return getattr(self, name)(**arguments)

    def describe_sales(self):
        return {"ok": True, "view": "sales", "columns": ["source_row", "invoice_no",
            "stock_code", "description", "quantity", "invoice_date", "unit_price",
            "customer_id", "country", "sales_amount", "is_duplicate"],
            "date_range": ["2010-12-01", "2011-12-09"],
            "rules": "英镑；正向销售额，非净销售额；订单按 invoice_no 去重；默认保留重复明细。日期左闭右开，2011年12月不完整。英国=United Kingdom。无成本、广告、完整退款数据。"}

    def search_business_rules(self, query):
        from vector_retrieval import get_vector_retriever
        return {"ok": True, "knowledge": get_vector_retriever().search(query, top_k=4)}

    def query_sales(self, sql):
        import time
        from ask_data import validate_sql
        from query_database import query_database
        validated = validate_sql(sql)
        import sqlglot
        key = sqlglot.parse_one(validated, read="sqlite").sql(dialect="sqlite", comments=False)
        failure = self.query_failures.get(key)
        if failure and (not failure["retryable"] or failure["count"] >= 2):
            return {"ok": False, "error_kind": "repeat_blocked", "retryable": False,
                    "error": "This SQL already failed. Correct SQL errors; identical timeout/busy SQL may be retried only once per task.",
                    "previous_error_kind": failure["error_kind"]}
        remaining = self.deadline - time.monotonic() if self.deadline else 5
        if remaining <= 0:
            raise ValueError("任务时间预算已用完")
        result = query_database(validated, max_rows=50, timeout_seconds=min(5, remaining))
        if not result.get("ok"):
            self.query_failures[key] = {"count": (failure["count"] if failure else 0) + 1,
                "retryable": result.get("retryable", False),
                "error_kind": result.get("error_kind", "unknown_error")}
        else:
            self.query_failures.pop(key, None)
        if result.get("ok"):
            query_id = f"q{len(self.results) + 1}"
            self.results[query_id] = {"sql": sql, "result": result}
            return {"query_id": query_id, **result}
        return result

    def compare_results(self, baseline_query_id, current_query_id):
        def scalar(query_id):
            record = self.results.get(query_id)
            if record is None:
                raise ValueError("query_id 不存在，必须先查询数据库")
            result = record["result"]
            rows = result["rows"]
            if result.get("truncated") or len(rows) != 1 or len(rows[0]) != 1:
                raise ValueError("只支持未截断的单行单数值结果")
            value = rows[0][0]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("查询结果不是数值")
            number = Decimal(str(value))
            if not number.is_finite():
                raise ValueError("查询结果不是有限数值")
            return number
        baseline, current = scalar(baseline_query_id), scalar(current_query_id)
        delta = current - baseline
        return {"ok": True, "baseline_query_id": baseline_query_id,
            "current_query_id": current_query_id, "baseline": str(baseline),
            "current": str(current), "difference": str(delta),
            "change_percent": str(round(delta / baseline * 100, 4)) if baseline else None,
            "note": "基准为0时增长率未定义。调用前须确认指标、单位和筛选口径可比较。"}
