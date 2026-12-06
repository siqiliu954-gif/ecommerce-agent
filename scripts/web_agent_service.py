"""Agent service shared by HTTP routes. No FastAPI dependency in this module."""
import asyncio
import json
import re
from datetime import datetime
from pathlib import Path

from agent_tools import AgentTools, TOOLS
from run_chat_agent import Conversation
from run_tool_agent import run_agent
from answer_format import ANSWER_RULES


def validate_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", value):
        raise ValueError("编号仅支持1到48位字母、数字、下划线和横线")
    return value


class AgentService:
    def __init__(self, root, config, engine=run_agent, completion_factory=None):
        self.root = Path(root)
        self.config = config
        self.engine = engine
        self.completion_factory = completion_factory

    def conversation(self, session_id):
        return Conversation(self.root / "data" / "agent_sessions" / f"web_{validate_id(session_id)}.json",
            max_turns=6, secrets=[self.config.get("DEEPSEEK_API_KEY"), self.config.get("TAVILY_API_KEY")])

    def history(self, session_id):
        memory = self.conversation(session_id)
        return {"session_id": session_id, "turns": memory.turns,
                "saved_turns": len(memory.turns), "context_turns": len(memory.messages()) // 2}

    def clear(self, session_id):
        self.conversation(session_id).clear()
        return {"ok": True, "session_id": session_id}

    async def execute(self, session_id, request_id, question, enable_web=False):
        validate_id(session_id)
        validate_id(request_id)
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 4000:
            raise ValueError("问题长度必须在1到4000字之间")
        question = question.strip()
        memory = self.conversation(session_id)
        path = self.root / "reports" / "api_agent_runs" / session_id / f"{request_id}.json"
        # Completed requests can be retried without paying for another model call.
        if path.exists():
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached.get("question") != memory.redact(question) or cached.get("mcp_enabled") != enable_web:
                raise ValueError("同一 request_id 不能用于不同问题或不同联网设置")
            return cached
        record = None
        sent_turns = len(memory.messages()) // 2
        if enable_web:
            if not self.config.get("TAVILY_API_KEY"):
                raise ValueError("尚未配置 Tavily 密钥，请关闭联网搜索或补齐配置")
            from tavily_mcp_bridge import SearchTools, connect_search
            from run_search_agent import EXTRA_RULES
            from tavily_mcp_bridge import SEARCH_SPEC, READ_SPEC, READ_RULES
            try:
                async with connect_search(self.config["TAVILY_API_KEY"]) as (mcp, remote):
                    toolbox = SearchTools(mcp, remote, asyncio.get_running_loop(), self.config["TAVILY_API_KEY"])
                    record = await asyncio.to_thread(self._work, question, memory, toolbox, TOOLS + [SEARCH_SPEC, READ_SPEC], EXTRA_RULES + READ_RULES)
                    record["web_search_calls"] = toolbox.search_count
                    record["web_read_calls"] = toolbox.read_count
            except Exception as exc:
                if record is None:
                    record = {"question": question, "status": "mcp_error", "answer": "MCP 连接失败，未生成分析答案。可关闭联网后重试。",
                              "calls": [], "error_type": type(exc).__name__}
                else:
                    record["mcp_cleanup_warning"] = type(exc).__name__
        else:
            record = await asyncio.to_thread(self._work, question, memory, AgentTools(), TOOLS, "")
        record.update({"session_id": session_id, "request_id": request_id,
            "history_turns_sent": sent_turns, "mcp_enabled": enable_web,
            "created_at": datetime.now().astimezone().isoformat()})
        # First write an auditable result, then update conversation memory.
        path.parent.mkdir(parents=True, exist_ok=True)
        safe = json.loads(memory.redact(json.dumps(record, ensure_ascii=False)))
        self._save(path, safe)
        try:
            saved = memory.commit(question, safe)
            safe["memory_saved"] = saved
        except OSError:
            safe["memory_saved"] = False
            safe["memory_warning"] = "结果已记录，但本轮记忆保存失败。"
        self._save(path, safe)
        return safe

    @staticmethod
    def _save(path, value):
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    def _work(self, question, memory, toolbox, definitions, extra_rules):
        extra_rules += ANSWER_RULES
        if self.completion_factory is not None:
            complete = self.completion_factory(memory, definitions, extra_rules)
            return self.engine(question, complete, toolbox, max_calls=8, seconds=240)
        from openai import OpenAI
        with OpenAI(api_key=self.config["DEEPSEEK_API_KEY"], base_url=self.config["DEEPSEEK_BASE_URL"],
                    timeout=60, max_retries=0) as client:
            def complete(messages, _definitions, timeout):
                response = client.chat.completions.create(model=self.config["DEEPSEEK_MODEL"],
                    messages=memory.enrich(messages, extra_rules), tools=definitions,
                    tool_choice="auto", max_tokens=2200, timeout=timeout,
                    extra_body={"thinking": {"type": "disabled"}})
                choice = response.choices[0]
                if choice.finish_reason not in ("stop", "tool_calls"):
                    raise ValueError("模型响应未完整结束")
                return choice.message.model_dump(include={"role", "content", "tool_calls"}, exclude_none=True)
            return self.engine(question, complete, toolbox, max_calls=8, seconds=240)
