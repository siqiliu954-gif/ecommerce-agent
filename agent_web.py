"""Browser UI; all model/tool execution happens behind the local FastAPI service."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import pandas as pd
import streamlit as st
from scripts.answer_format import split_answer

API = os.getenv("AGENT_API_URL", "http://127.0.0.1:8000").rstrip("/")
DETAIL_LABEL = "\u4f9d\u636e\u4e0e\u8bf4\u660e"
st.set_page_config(page_title="电商经营分析 Agent", page_icon="📊", layout="wide")


def api(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=330) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            detail = json.load(exc).get("detail", "接口请求失败")
        except Exception:
            detail = "接口请求失败"
        raise RuntimeError(f"HTTP {exc.code}：{detail}") from None
    except (URLError, TimeoutError, ConnectionError, OSError):
        raise RuntimeError("连接失败或请求超时。请确认后端已启动；可点击重试，同一请求不会重复执行已记录的模型任务。") from None


def show_record(record):
    if record.get("status") != "answered":
        st.warning("本轮未正常完成：" + record.get("status", "unknown"))
    if record.get("memory_warning"):
        st.warning(record["memory_warning"])
    main_answer, detail_answer = split_answer(record.get("answer", ""))
    st.markdown(main_answer)
    if detail_answer:
        with st.expander(DETAIL_LABEL):
            st.markdown(detail_answer)
    calls = record.get("calls", [])
    st.caption(f"沿用 {record.get('history_turns_sent', 0)} 轮上下文 · 工具调用 {len(calls)} 次 · 执行约 {record.get('elapsed_seconds', 0)} 秒")
    for index, call in enumerate(calls):
        result = call.get("result", {})
        if call["name"] == "query_sales" and result.get("ok"):
            st.dataframe(pd.DataFrame(result["rows"], columns=result["columns"]), hide_index=True, width="stretch")
            if result.get("truncated"):
                st.warning("此查询最多返回50行，当前结果已截断。")
    with st.expander("查看工具调用、SQL 和检索来源"):
        for index, call in enumerate(calls, 1):
            st.markdown(f"**{index}. {call['name']}**")
            st.code(call.get("arguments", "{}"), language="json")
            st.json(call.get("result", {}))
    st.download_button("下载本轮记录", json.dumps(record, ensure_ascii=False, indent=2),
        file_name=record.get("request_id", "analysis") + ".json", mime="application/json",
        key="download_" + record.get("request_id", uuid4().hex))


st.title("电商经营分析 Agent")
st.caption("分析销售、订单和客单价，支持连续追问及按需联网搜索。")
if "session_id" not in st.session_state:
    st.session_state.session_id = uuid4().hex
    st.session_state.messages = []
    st.session_state.pending = None

with st.sidebar:
    st.subheader("会话")
    st.caption("会话编号")
    st.code(st.session_state.session_id)
    st.caption("最多保留6轮问答作为上下文；运行完成后可查看工具记录。")
    web = st.checkbox("允许联网搜索", value=False, help="需要 Tavily 配置，使用其账号额度。纯销售查询无需开启。")
    if st.button("新建会话", disabled=st.session_state.pending is not None):
        st.session_state.session_id = uuid4().hex
        st.session_state.messages = []
        st.rerun()
    restored_id = st.text_input("恢复已有会话编号", max_chars=48)
    if st.button("恢复会话", disabled=st.session_state.pending is not None):
        import re
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", restored_id):
            st.error("请输入有效的会话编号")
        else:
            try:
                history = api("GET", "/sessions/" + restored_id)
                st.session_state.session_id = restored_id
                st.session_state.messages = [message for turn in history["turns"] for message in
                    [{"role": "user", "content": turn["question"]}, {"role": "assistant", "content": turn["answer"]}]]
                st.rerun()
            except RuntimeError as exc:
                st.error(str(exc))
    if st.button("清除当前会话记忆", disabled=st.session_state.pending is not None):
        try:
            api("DELETE", "/sessions/" + st.session_state.session_id)
            st.session_state.messages = []
            st.rerun()
        except RuntimeError as exc:
            st.error(str(exc))

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        if "record" in message:
            show_record(message["record"])
        else:
            st.markdown(message["content"])

question = st.chat_input("例如：2011年10月英国的订单量是多少？", max_chars=4000,
                         disabled=st.session_state.pending is not None)
if question and question.strip():
    st.session_state.pending = {"session_id": st.session_state.session_id, "request_id": uuid4().hex,
                                "question": question.strip(), "enable_web": web}
    st.session_state.messages.append({"role": "user", "content": question.strip()})
    st.rerun()

if st.session_state.pending is not None:
    with st.chat_message("assistant"):
        try:
            with st.spinner("Agent 正在选择工具并分析……"):
                record = api("POST", "/chat", st.session_state.pending)
            st.session_state.messages.append({"role": "assistant", "record": record})
            st.session_state.messages = st.session_state.messages[-12:]
            st.session_state.pending = None
            st.rerun()
        except RuntimeError as exc:
            st.error(str(exc))
            if st.button("重试当前请求"):
                st.rerun()
            if st.button("停止等待并新建会话"):
                st.session_state.pending = None
                st.session_state.session_id = uuid4().hex
                st.session_state.messages = []
                st.rerun()
