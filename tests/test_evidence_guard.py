import contextlib
import io
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts')]
from evidence_guard import evidence_issue
from run_tool_agent import run_agent


class FakeTools:
    def call(self, name, args):
        return {'ok': True, 'query_id': 'q1', 'rows': [[35]], 'columns': ['orders']}


class GuardTests(unittest.TestCase):
    def test_actual_failed_france_response_is_rejected(self):
        answer = '2011年10月，法国的订单量是 150 单。\n查询：query_id q2'
        self.assertEqual(evidence_issue(answer, [])['code'], 'unknown_query_id')

    def test_number_without_query_id_is_also_rejected(self):
        self.assertEqual(evidence_issue('法国订单量为150单', [])['code'], 'missing_sql_evidence')
        self.assertEqual(evidence_issue('**150**', [])['code'], 'missing_sql_evidence')

    def test_previous_or_failed_query_cannot_count_as_evidence(self):
        calls = [{'name': 'query_sales', 'result': {'ok': False, 'query_id': 'q2'}}]
        self.assertEqual(evidence_issue('订单量35单 q2', calls)['code'], 'unknown_query_id')
        calls = [{'name': 'query_sales', 'result': {'ok': True, 'query_id': 'q1'}}]
        self.assertEqual(evidence_issue('订单量35单 q2', calls)['code'], 'unknown_query_id')

    def test_current_successful_query_reference_is_allowed(self):
        calls = [{'name': 'query_sales', 'result': {'ok': True, 'query_id': 'q1'}}]
        self.assertIsNone(evidence_issue('法国订单量35单 q1', calls))

    def test_clarification_refusal_and_web_metadata_still_allowed(self):
        for answer in ['请补充年份和月份，例如2011年10月。', '缺少成本数据，无法计算利润。',
                       '官方数据集覆盖2010-12-01至2011-12-09，共541909条记录。']:
            self.assertIsNone(evidence_issue(answer, []))

    def test_engine_rejects_draft_then_queries_and_corrects(self):
        sequence = iter([
            {'role': 'assistant', 'content': '法国订单量150单，query_id q2'},
            {'role': 'assistant', 'tool_calls': [{'id': 'call1', 'type': 'function', 'function': {'name': 'query_sales', 'arguments': '{"sql":"SELECT ..."}'}}]},
            {'role': 'assistant', 'content': '法国订单量35单，query_id q1'}])
        seen = []
        def complete(messages, tools, timeout):
            seen.append(list(messages))
            return next(sequence)
        with contextlib.redirect_stdout(io.StringIO()):
            record = run_agent('那法国呢？', complete, FakeTools())
        self.assertEqual(record['status'], 'answered')
        self.assertIn('35', record['answer'])
        self.assertNotIn('150', record['answer'])
        self.assertEqual(len(record['evidence_rejections']), 1)
        self.assertEqual(len(record['calls']), 1)
        self.assertTrue(any(message['role'] == 'system' and '证据校验' in message['content'] for message in seen[1]))

    def test_repeated_fabrication_stops_without_returning_draft(self):
        def complete(*args):
            return {'role': 'assistant', 'content': '法国订单量150单，q2'}
        with contextlib.redirect_stdout(io.StringIO()):
            record = run_agent('法国呢', complete, FakeTools())
        self.assertEqual(record['status'], 'evidence_error')
        self.assertNotIn('150', record['answer'])
        self.assertEqual(len(record['evidence_rejections']), 2)


if __name__ == '__main__':
    unittest.main()
