"""Offline service regression checks. No model/network calls or FastAPI needed."""
import asyncio
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from web_agent_service import AgentService


class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = {"DEEPSEEK_API_KEY": "dummy-secret", "DEEPSEEK_BASE_URL": "unused", "DEEPSEEK_MODEL": "fake"}
        self.seen = []
        def factory(memory, definitions, rules):
            def complete(messages, _tools, timeout):
                enriched = memory.enrich(messages)
                self.seen.append(enriched)
                return {"role": "assistant", "content": "reply"}
            return complete
        self.service = AgentService(self.temp.name, self.config, completion_factory=factory)

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def test_request_retry_is_not_executed_twice(self):
        first = await self.service.execute("alice", "req1", "question")
        second = await self.service.execute("alice", "req1", "question")
        self.assertEqual(first, second)
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(len(self.service.history("alice")["turns"]), 1)

    async def test_history_is_sent_and_sessions_are_independent(self):
        await self.service.execute("alice", "r1", "UK orders?")
        result = await self.service.execute("alice", "r2", "France?")
        self.assertEqual(result["history_turns_sent"], 1)
        self.assertEqual(self.seen[-1][1]["content"], "UK orders?")
        self.assertEqual(self.seen[-1][-1]["content"], "France?")
        other = await self.service.execute("bob", "r1", "new question")
        self.assertEqual(other["history_turns_sent"], 0)

    async def test_conflicting_request_id_rejected(self):
        await self.service.execute("alice", "r1", "first")
        with self.assertRaises(ValueError):
            await self.service.execute("alice", "r1", "second")
        self.assertEqual(len(self.seen), 1)

    async def test_clear_persists(self):
        await self.service.execute("alice", "r1", "first")
        self.service.clear("alice")
        self.assertEqual(self.service.history("alice")["turns"], [])

    async def test_ids_cannot_collide_between_sessions(self):
        one = await self.service.execute("a_b", "c", "first session")
        two = await self.service.execute("a", "b_c", "other session")
        self.assertNotEqual(one["question"], two["question"])
        self.assertEqual(len(self.seen), 2)

    async def test_bad_input_rejected(self):
        for session, request, question in [("../outside", "r", "x"), ("s", "../../x", "x"), ("s", "r", "   "), ("s", "r", "x" * 4001)]:
            with self.assertRaises(ValueError):
                await self.service.execute(session, request, question)
        self.assertEqual(self.seen, [])

    async def test_model_failure_not_saved_as_memory(self):
        def factory(*args):
            def complete(*args):
                raise RuntimeError("dummy-secret")
            return complete
        self.service.completion_factory = factory
        result = await self.service.execute("s", "r", "question")
        self.assertEqual(result["status"], "request_error")
        self.assertFalse(result["memory_saved"])
        self.assertNotIn("dummy-secret", str(result))

    async def test_tool_trace_uses_existing_engine(self):
        def factory(*args):
            def complete(messages, *args):
                if messages[-1]["role"] != "tool":
                    return {"role": "assistant", "tool_calls": [{"id": "tool1", "type": "function",
                        "function": {"name": "describe_sales", "arguments": "{}"}}]}
                return {"role": "assistant", "content": "view found"}
            return complete
        self.service.completion_factory = factory
        with contextlib.redirect_stdout(io.StringIO()):
            result = await self.service.execute("s", "r", "describe")
        self.assertEqual(result["calls"][0]["name"], "describe_sales")
        self.assertEqual(result["calls"][0]["result"]["view"], "sales")

    async def test_missing_web_key_is_explicit(self):
        with self.assertRaises(ValueError):
            await self.service.execute("s", "r", "search", enable_web=True)
        self.assertEqual(self.seen, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
