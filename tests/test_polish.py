import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from answer_format import split_answer, DETAIL_HEADING
import start_agent


class AnswerTests(unittest.TestCase):
    def test_split_keeps_main_and_sources(self):
        text = "结果35单。月份不完整。\n\n" + DETAIL_HEADING + "\n来源 q1 和 metrics.md"
        main, detail = split_answer(text)
        self.assertIn("月份不完整", main)
        self.assertEqual(detail, "来源 q1 和 metrics.md")

    def test_old_or_unexpected_output_is_preserved(self):
        for text in ["普通原回答", DETAIL_HEADING + "\n全部内容", "# other\nline"]:
            self.assertEqual(split_answer(text), (text, ""))

    def test_heading_in_code_does_not_split(self):
        text = "样例\n```markdown\n" + DETAIL_HEADING + "\n```\n正文"
        self.assertEqual(split_answer(text), (text, ""))


class LauncherTests(unittest.TestCase):
    def test_busy_port_never_starts_or_stops_processes(self):
        with patch.object(start_agent, "port_busy", return_value=True), patch.object(start_agent.subprocess, "Popen") as popen:
            self.assertEqual(start_agent.start(ROOT, sys.executable, False), 1)
            popen.assert_not_called()

    def test_failed_second_spawn_cleans_first_child(self):
        child = Mock()
        child.poll.return_value = None
        with tempfile.TemporaryDirectory() as tmp, patch.object(start_agent, "port_busy", return_value=False), patch.object(start_agent.subprocess, "Popen", side_effect=[child, OSError("spawn failed")]):
            self.assertEqual(start_agent.start(Path(tmp), sys.executable, False), 1)
            child.terminate.assert_called_once()
            child.wait.assert_called_once()

    def test_ctrl_c_stops_both_owned_children(self):
        children = [Mock(), Mock()]
        for child in children:
            child.poll.return_value = None
        with tempfile.TemporaryDirectory() as tmp, patch.object(start_agent, "port_busy", return_value=False), patch.object(start_agent, "ready", return_value=True), patch.object(start_agent.subprocess, "Popen", side_effect=children) as popen, patch.object(start_agent.time, "sleep", side_effect=KeyboardInterrupt):
            self.assertEqual(start_agent.start(Path(tmp), sys.executable, False), 0)
            self.assertEqual(popen.call_count, 2)
            for child in children:
                child.terminate.assert_called_once()
                child.wait.assert_called_once()


if __name__ == "__main__":
    unittest.main()
