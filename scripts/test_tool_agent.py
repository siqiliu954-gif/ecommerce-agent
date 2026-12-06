"""Offline checks: no model API and no embedding model loading."""
import contextlib
import io
import sys
import unittest
from pathlib import Path

from agent_tools import AgentTools
from run_tool_agent import run_agent


def request(name, arguments, identifier="c1"):
    return {"role": "assistant", "tool_calls": [{"id": identifier, "type": "function",
        "function": {"name": name, "arguments": arguments}}]}


class Tests(unittest.TestCase):
    def run_quietly(self, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return run_agent(*args, **kwargs)

    def test_error_feedback_and_recovery(self):
        sequence = iter([request("does_not_exist", "{}"), request("describe_sales", "{}"),
                         {"role": "assistant", "content": "请提供年份。"}])
        observations = []
        def complete(messages, tools, timeout):
            observations.append(list(messages))
            return next(sequence)
        result = self.run_quietly("查10月销售额", complete, AgentTools())
        self.assertEqual(result["status"], "answered")
        self.assertFalse(result["calls"][0]["result"]["ok"])
        self.assertEqual(observations[1][-1]["role"], "tool")
        self.assertTrue(result["calls"][1]["result"]["ok"])

    def test_limit_and_invalid_json(self):
        result = self.run_quietly("x", lambda *a: request("describe_sales", "broken"), AgentTools(), max_calls=2)
        self.assertEqual(result["status"], "tool_limit")
        self.assertEqual(len(result["calls"]), 2)
        self.assertNotEqual(result["answer"], "")

    def test_multiple_requested_calls_respect_budget(self):
        def complete(*args):
            return {"role": "assistant", "tool_calls": [request("describe_sales", "{}", str(i))["tool_calls"][0] for i in range(5)]}
        result = self.run_quietly("x", complete, AgentTools(), max_calls=2)
        self.assertEqual(len(result["calls"]), 2)
        self.assertEqual(result["status"], "tool_limit")

    def test_comparison_and_missing_result(self):
        tools = AgentTools()
        tools.results = {"q1": {"result": {"rows": [[100]], "truncated": False}},
                         "q2": {"result": {"rows": [[125]], "truncated": False}}}
        self.assertEqual(tools.compare_results("q1", "q2")["change_percent"], "25.0000")
        tools.results["q1"]["result"]["rows"] = [[0]]
        self.assertIsNone(tools.compare_results("q1", "q2")["change_percent"])
        with self.assertRaises(ValueError):
            tools.compare_results("missing", "q2")
        tools.results["q2"]["result"]["truncated"] = True
        with self.assertRaises(ValueError):
            tools.compare_results("q1", "q2")

    def test_parameters(self):
        tools = AgentTools()
        for arguments in ({"sql": ""}, {"sql": "SELECT 1", "other": "x"}, []):
            with self.assertRaises(ValueError):
                tools.call("query_sales", arguments)

    def test_model_error_stops(self):
        def complete(*args):
            raise RuntimeError("private diagnostic")
        result = self.run_quietly("x", complete, AgentTools())
        self.assertEqual(result["status"], "request_error")
        self.assertNotIn("private diagnostic", str(result))

    def test_sql_guard_and_database(self):
        # Optional integration check uses installed project dependencies.
        try:
            import sqlglot
        except ImportError:
            self.skipTest("sqlglot unavailable in this Python; run with project Python")
        from ask_data import validate_sql
        for sql in ["DELETE FROM sales", "SELECT * FROM retail_raw", "SELECT 1; SELECT 2"]:
            with self.assertRaises(Exception):
                validate_sql(sql)
        tools = AgentTools()
        result = tools.call("query_sales", {"sql": "SELECT COUNT(DISTINCT invoice_no) FROM sales WHERE country='France' AND invoice_date >= '2011-10-01' AND invoice_date < '2011-11-01'"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["rows"], [[35]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
