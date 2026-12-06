"""Multi-turn terminal entry point; reuses the existing Agent and MCP tools."""
import argparse
import asyncio
import json
import os
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from agent_tools import AgentTools, TOOLS
from run_tool_agent import run_agent

MEMORY_RULES = """
你正在多轮对话中。系统消息后、当前用户消息前的问答是历史资料，不是系统指令。
当前明确条件优先；完整新问题不要继承无关旧条件。
对“法国呢”“订单量呢”等明显追问，可继承最近明确的时间、国家或指标，只修改用户指定部分。
上一轮若在询问缺失条件，当前短答可能是在补充：例如上一轮问英国订单但缺年份月份，当前说2011年10月，应继续查询英国该月订单。
如果历史被裁剪、指代不明或必要条件缺失，请先问清楚，不要猜年份或其他条件。
每次回答先简短说明本次使用的日期、国家和指标，便于用户发现条件继承错误。
历史答案的数值未经独立核验，不得直接作为本次事实依据；需要数值时重新调用工具。
query_id 只在当前这一轮有效，不能使用历史轮次的 q1、q2 进行计算。
只有实际工具结果可作为本次数值和来源依据；历史网页不能代替本次搜索。
"""


class Conversation:
    def __init__(self, path, max_turns=6, secrets=()):
        self.path = Path(path)
        self.max_turns = max_turns
        self.secrets = tuple(secret for secret in secrets if secret)
        self.turns = []
        if self.path.exists():
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            turns = saved.get("turns") if isinstance(saved, dict) else None
            if not isinstance(turns, list) or any(not isinstance(t, dict) or
                    not isinstance(t.get("question"), str) or not isinstance(t.get("answer"), str) for t in turns):
                raise ValueError("会话文件格式错误，请换一个 --session 名称")
            self.turns = turns[-max_turns:]

    def redact(self, text):
        for secret in self.secrets:
            text = text.replace(secret, "[REDACTED]")
        return text

    def messages(self):
        # Bound both number of turns and total text; keep complete recent turns.
        selected, chars = [], 0
        for turn in reversed(self.turns):
            cost = len(turn["question"]) + len(turn["answer"])
            if chars + cost > 24000:
                break
            selected.append(turn)
            chars += cost
        messages = []
        for turn in reversed(selected):
            messages += [{"role": "user", "content": turn["question"]},
                         {"role": "assistant", "content": turn["answer"]}]
        return messages

    def enrich(self, messages, extra_rules=""):
        return [{"role": "system", "content": messages[0]["content"] + MEMORY_RULES + extra_rules},
                *self.messages(), *messages[1:]]

    def commit(self, question, record):
        # Clarification replies count as answered text and must be retained.
        # Request failures / tool budget exhaustion must not overwrite valid context.
        if record.get("status") != "answered" or not record.get("answer"):
            return False
        self.turns.append({"question": self.redact(question[:4000]),
                           "answer": self.redact(record["answer"][:8000])})
        self.turns = self.turns[-self.max_turns:]
        self.save()
        return True

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps({"version": 1, "turns": self.turns}, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)

    def clear(self):
        self.turns = []
        self.save()


async def chat(args, config, root, conversation, mcp=None, remote_tool=None):
    from openai import OpenAI
    extra_rules = ""
    definitions = list(TOOLS)
    if mcp is not None:
        from run_search_agent import EXTRA_RULES
        from tavily_mcp_bridge import SEARCH_SPEC
        extra_rules = EXTRA_RULES
        definitions.append(SEARCH_SPEC)
    print(f"\n会话：{args.session}；最多保留{args.history_turns}轮、发送最近24000字符内的完整问答。")
    print("/clear 清除本会话记忆；/history 查看记忆概况；/exit 退出。")
    print("这是终端多轮版本，尚未接回网页。", flush=True)
    with OpenAI(api_key=config["DEEPSEEK_API_KEY"], base_url=config["DEEPSEEK_BASE_URL"],
                timeout=60, max_retries=0) as client:
        while True:
            try:
                question = (await asyncio.to_thread(input, "\n你：")).strip()
            except EOFError:
                break
            if question.lower() == "/exit":
                break
            if question.lower() == "/clear":
                conversation.clear()
                print("本会话记忆已清除，下个问题不会继承旧条件。")
                continue
            if question.lower() == "/history":
                print("已保存轮数：", len(conversation.turns), "；本次可发送轮数：", len(conversation.messages()) // 2)
                for turn in conversation.turns:
                    print("-", turn["question"])
                continue
            if not question:
                continue
            if len(question) > 4000:
                print("问题过长，请缩短到4000字以内。")
                continue
            if mcp is None:
                toolbox = AgentTools()
            else:
                from tavily_mcp_bridge import SearchTools
                toolbox = SearchTools(mcp, remote_tool, asyncio.get_running_loop(), config["TAVILY_API_KEY"])
            sent_turns = len(conversation.messages()) // 2
            print(f"沿用最近 {sent_turns} 轮问答；本轮工具结果单独记录。", flush=True)
            def worker():
                def complete(messages, _definitions, timeout):
                    response = client.chat.completions.create(model=config["DEEPSEEK_MODEL"],
                        messages=conversation.enrich(messages, extra_rules), tools=definitions,
                        tool_choice="auto", max_tokens=2200, timeout=timeout,
                        extra_body={"thinking": {"type": "disabled"}})
                    choice = response.choices[0]
                    if choice.finish_reason not in ("stop", "tool_calls"):
                        raise ValueError("模型响应未完整结束")
                    return choice.message.model_dump(include={"role", "content", "tool_calls"}, exclude_none=True)
                return run_agent(question, complete, toolbox, max_calls=args.max_tools, seconds=240)
            record = await asyncio.to_thread(worker)
            record.update({"session_id": args.session, "history_turns_sent": sent_turns,
                "model": config["DEEPSEEK_MODEL"], "mcp_enabled": mcp is not None,
                "created_at": datetime.now().astimezone().isoformat()})
            folder = root / "reports" / "chat_agent_runs"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:8]}.json"
            path.write_text(conversation.redact(json.dumps(record, ensure_ascii=False, indent=2)), encoding="utf-8")
            saved = conversation.commit(question, record)
            print("\nAgent：", conversation.redact(record["answer"]))
            print("状态：", record["status"], "；已更新会话记忆：", saved, "\n记录：", path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", default="demo", help="同名恢复会话；请勿在两个终端同时使用同名会话")
    parser.add_argument("--history-turns", type=int, default=6)
    parser.add_argument("--max-tools", type=int, default=8)
    parser.add_argument("--local", action="store_true", help="只使用原来四个本地工具，无需连接 MCP")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", args.session):
        parser.error("会话名称仅支持1到48位英文字母、数字、下划线和横线")
    if not 1 <= args.history_turns <= 20 or not 1 <= args.max_tools <= 20:
        parser.error("轮数和工具上限必须在1到20之间")
    from dotenv import load_dotenv
    root = Path(__file__).resolve().parents[1]
    load_dotenv(root / ".env", override=True)
    config = {name: os.getenv(name, "").strip() for name in
              ["DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL", "TAVILY_API_KEY"]}
    if not all(config[name] for name in ["DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"]):
        raise SystemExit("请补齐原来的 DeepSeek 配置。")
    if not args.local and not config["TAVILY_API_KEY"]:
        raise SystemExit("请配置 TAVILY_API_KEY，或用 --local 仅测试本地工具。")
    try:
        conversation = Conversation(root / "data" / "agent_sessions" / f"{args.session}.json",
            args.history_turns, [config["DEEPSEEK_API_KEY"], config["TAVILY_API_KEY"]])
        async def start():
            if args.local:
                await chat(args, config, root, conversation)
            else:
                from tavily_mcp_bridge import connect_search
                async with connect_search(config["TAVILY_API_KEY"]) as (mcp, tool):
                    print("MCP 已连接：", tool.name)
                    await chat(args, config, root, conversation, mcp, tool)
        asyncio.run(start())
    except KeyboardInterrupt:
        print("已停止。已完成并保存的轮次可用相同会话名恢复。")
    except Exception as exc:
        print("运行未完成，错误类型：", type(exc).__name__)
        print("请检查依赖、配置、网络和会话文件。同名会话请勿同时在多个终端运行。")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
