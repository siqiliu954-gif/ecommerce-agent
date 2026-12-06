"""Run from scripts/: python scripts/evaluate_chat_api.py --run.

Calls the running local API in isolated sessions. Does not load API keys.
Numeric checks grade SQL tool output, not overall answer correctness.
"""
import argparse
import json
import math
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


def request(base, path, body=None, method=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = Request(base + path, data=data, method=method,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=330) as response:
        return json.load(response)


def successful_queries(record):
    return [c["result"] for c in record.get("calls", [])
            if c.get("name") == "query_sales" and c.get("result", {}).get("ok") is True]


def numeric_match(record, expected):
    # Accept only a complete scalar query result; ignore numbers in prose.
    for result in successful_queries(record):
        rows = result.get("rows", [])
        if result.get("truncated") or len(rows) != 1 or len(rows[0]) != 1:
            continue
        value = rows[0][0]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if math.isfinite(value) and math.isclose(value, expected, abs_tol=0.011, rel_tol=0):
                return True
    return False


def reference(root, country, month, end, metric):
    expression = {"orders": "COUNT(DISTINCT invoice_no)",
                  "sales": "ROUND(SUM(sales_amount), 2)"}[metric]
    db = root / "data" / "ecommerce.db"
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        connection.execute("PRAGMA query_only=ON")
        sql = (f"SELECT {expression} FROM sales WHERE country = ? "
               "AND invoice_date >= ? AND invoice_date < ?")
        value = connection.execute(sql, (country, month, end)).fetchone()[0]
    if value is None:
        raise ValueError("Reference query returned NULL")
    return {"sql": sql, "parameters": [country, month, end], "value": value}


def grade(record, expected=None):
    if record.get("status") != "answered":
        return "fail", "Agent did not return an answered result"
    if expected is not None:
        return ("pass", "SQL scalar matches reference; review final prose separately") if numeric_match(record, expected) else ("fail", "No complete scalar SQL result matches reference")
    if successful_queries(record):
        return "fail", "Query executed although this case needs clarification or refusal"
    return "manual_review", "No successful sales query; inspect whether clarification/refusal is appropriate"


def run(base, root):
    health = request(base, "/health")
    if not health.get("model_configured"):
        raise ValueError("Backend model is not configured")
    token = "eval_" + uuid4().hex[:12]
    sessions = [token + "_follow", token + "_clarify", token + "_scope"]
    results = []
    def chat(label, session, question, ref=None):
        payload = {"session_id": session, "request_id": uuid4().hex,
                   "question": question, "enable_web": False}
        print(f"Running: {label}", flush=True)
        record = request(base, "/chat", payload)
        status, reason = grade(record, None if ref is None else ref["value"])
        results.append({"case": label, "grade": status, "reason": reason,
                        "reference": ref, "record": record})
        print(f"  {status}", flush=True)
        return payload, record
    def check(label, passed, detail):
        results.append({"case": label, "grade": "pass" if passed else "fail", "detail": detail})
    try:
        uk = reference(root, "United Kingdom", "2011-10-01", "2011-11-01", "orders")
        fr = reference(root, "France", "2011-10-01", "2011-11-01", "orders")
        de = reference(root, "Germany", "2011-11-01", "2011-12-01", "sales")
        payload, first = chat("explicit UK October orders", sessions[0], "2011年10月英国的订单量是多少？", uk)
        before = request(base, "/sessions/" + sessions[0])
        cached = request(base, "/chat", payload)
        after = request(base, "/sessions/" + sessions[0])
        check("retry same request", cached == first and before == after,
              "Response must match and memory must not gain another turn")
        chat("inherit date and metric", sessions[0], "那法国呢？", fr)
        chat("explicit conditions replace history", sessions[0], "改查2011年11月德国的销售额。", de)
        restored = request(base, "/sessions/" + sessions[0])
        check("read saved session", len(restored.get("turns", [])) == 3,
              "Three answered turns should be saved; reading is not a restart test")
        request(base, "/sessions/" + sessions[0], method="DELETE")
        cleared = request(base, "/sessions/" + sessions[0])
        check("clear memory", cleared.get("turns") == [], "History must be empty")
        _, rec = chat("after clear do not inherit", sessions[0], "那法国呢？")
        check("zero history after clear", rec.get("history_turns_sent") == 0, "No prior turn should be sent")
        _, rec = chat("missing date asks clarification", sessions[1], "英国的订单量是多少？")
        check("isolated session", rec.get("history_turns_sent") == 0, "Other session must not supply date")
        chat("complete missing date", sessions[1], "2011年10月。", uk)
        chat("unsupported profit", sessions[2], "2011年10月法国的利润是多少？")
        try:
            request(base, "/chat", {**payload, "question": "different question"})
        except HTTPError as exc:
            check("reject conflicting request id", exc.code == 400, f"HTTP {exc.code}")
        else:
            check("reject conflicting request id", False, "Conflicting request was accepted")
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        # Do not automatically retry a potentially running model request.
        results.append({"case": "run interrupted", "grade": "error", "error_type": type(exc).__name__})
        print("Stopped; partial report will be saved. No automatic retry.", flush=True)
    finally:
        folder = root / "reports"
        folder.mkdir(exist_ok=True)
        stem = "chat_acceptance_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + token[-6:]
        summary = {key: sum(r["grade"] == key for r in results)
                   for key in ["pass", "fail", "manual_review", "error"]}
        report = {"created_at": datetime.now().astimezone().isoformat(), "sessions": sessions,
                  "summary": summary, "overall_answer_correctness": "not_graded_requires_human_review",
                  "cases": results}
        (folder / (stem + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        lines = ["# Chat API acceptance", "", json.dumps(summary), "",
                 "Numeric passes grade SQL results only. Review answers and clarification text manually.",
                 "Reference SQL is independently specified, but uses the same database and sales view.", ""]
        for item in results:
            lines += [f"## {item['case']} — {item['grade']}", "", item.get("reason", item.get("detail", "")), ""]
            if item.get("reference"):
                lines += ["Reference: " + json.dumps(item["reference"], ensure_ascii=False), ""]
            if item.get("record"):
                lines += [item["record"].get("answer", ""), ""]
        (folder / (stem + ".md")).write_text("\n".join(lines), encoding="utf-8")
        print("Summary:", summary)
        print("Report:", folder / (stem + ".md"))
        print("Details:", folder / (stem + ".json"))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="Execute seven model-backed turns; uses API credits")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    if not args.run:
        parser.print_help()
        return
    # Loopback only; no API credentials are read or sent by this runner.
    run("http://127.0.0.1:8000", args.root)


if __name__ == "__main__":
    main()
