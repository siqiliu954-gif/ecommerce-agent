"""Offline checks of message assembly and persistence, not model quality."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from run_chat_agent import Conversation


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "session.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_clarification_is_kept_before_user_supplement(self):
        memory = Conversation(self.path)
        memory.commit("英国订单量是多少？", {"status": "answered", "answer": "请补充年份和月份。"})
        messages = memory.enrich([{"role": "system", "content": "rules"}, {"role": "user", "content": "2011年10月"}])
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertEqual(messages[1]["content"], "英国订单量是多少？")
        self.assertEqual(messages[-1]["content"], "2011年10月")

    def test_persist_and_reload(self):
        memory = Conversation(self.path)
        memory.commit("query", {"status": "answered", "answer": "reply"})
        self.assertEqual(Conversation(self.path).turns, memory.turns)

    def test_failure_does_not_replace_previous_context(self):
        memory = Conversation(self.path)
        memory.commit("good", {"status": "answered", "answer": "reply"})
        for status in ["request_error", "tool_limit", "time_limit", "empty_answer"]:
            self.assertFalse(memory.commit("bad", {"status": status, "answer": "error"}))
        self.assertEqual(len(memory.turns), 1)

    def test_max_turns_and_clear(self):
        memory = Conversation(self.path, max_turns=2)
        for i in range(4):
            memory.commit(str(i), {"status": "answered", "answer": "reply"})
        self.assertEqual([t["question"] for t in memory.turns], ["2", "3"])
        memory.clear()
        self.assertEqual(Conversation(self.path).messages(), [])

    def test_char_budget_keeps_complete_turns(self):
        memory = Conversation(self.path)
        for _ in range(6):
            memory.commit("q" * 4000, {"status": "answered", "answer": "a" * 8000})
        messages = memory.messages()
        self.assertEqual(len(messages), 4)
        self.assertEqual(sum(len(m["content"]) for m in messages), 24000)

    def test_redaction_and_independent_sessions(self):
        memory = Conversation(self.path, secrets=["example-secret"])
        memory.commit("example-secret", {"status": "answered", "answer": "example-secret"})
        self.assertNotIn("example-secret", self.path.read_text())
        self.assertEqual(Conversation(self.path.with_name("other.json")).turns, [])

    def test_existing_tool_messages_preserved(self):
        memory = Conversation(self.path)
        original = [{"role": "system", "content": "base"}, {"role": "user", "content": "q"},
                    {"role": "assistant", "tool_calls": [{"id": "a"}]},
                    {"role": "tool", "tool_call_id": "a", "content": "result"}]
        enriched = memory.enrich(original, " extra")
        self.assertEqual(enriched[1:], original[1:])
        self.assertEqual(original[0]["content"], "base")


if __name__ == "__main__":
    unittest.main(verbosity=2)
