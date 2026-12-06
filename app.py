import json
import os
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from langgraph.checkpoint.sqlite import SqliteSaver
from openai import APIError


PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from workflow_agent import build_workflow
from resolve_question import resolve_question


def run_analysis(question, use_context, model_config):
    thread_id = uuid4().hex
    status_box = st.status("正在分析……", expanded=True)

    try:
        analysis_question = question

        previous_context = st.session_state.get(
            "last_successful_context"
        )

        if use_context and previous_context:
            status_box.write("正在结合上次分析理解问题……")

            resolved = resolve_question(
                question,
                previous_context,
                model_config,
            )

            if resolved["status"] == "clarify":
                status_box.update(
                    label="需要补充信息",
                    state="complete",
                )
                st.info(resolved["message"])
                return None

            analysis_question = resolved["question"]

        status_box.write(f"本次分析问题：{analysis_question}")

        run_config = {
            "configurable": {"thread_id": thread_id}
        }

        checkpoint_file = (
            PROJECT_ROOT / "data" / "checkpoints.sqlite"
        )

        with SqliteSaver.from_conn_string(
            str(checkpoint_file)
        ) as checkpointer:
            workflow = build_workflow(
                model_config,
                checkpointer=checkpointer,
            )

            labels = {
                "retrieve": "业务规则检索已结束",
                "generate": "查询方案生成已结束",
                "execute": "查询校验与执行已结束",
                "summarize": "中文回答生成已结束",
            }

            for update in workflow.stream(
                {
                    "question": analysis_question,
                    "attempts": 0,
                    "error": "",
                },
                config=run_config,
                stream_mode="updates",
            ):
                for node, values in update.items():
                    status_box.write(labels.get(node, node))

                    if (
                        isinstance(values, dict)
                        and values.get("status") == "repair"
                    ):
                        status_box.write(
                            "查询失败，正在检查是否可以修正。"
                        )

            final_state = workflow.get_state(
                run_config
            ).values

        record = {
            "run_id": thread_id,
            "created_at": datetime.now().astimezone().isoformat(),
            "model": model_config["DEEPSEEK_MODEL"],
            "original_question": question,
            "state": final_state,
        }

        runs_dir = PROJECT_ROOT / "reports" / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)

        record_file = runs_dir / f"{thread_id}.json"
        record_file.write_text(
            json.dumps(record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        if (
            final_state.get("status") == "done"
            and final_state.get("result", {}).get("ok")
        ):
            st.session_state["last_successful_context"] = {
                "question": final_state["question"],
                "sql": final_state["sql"],
            }

        failed = final_state.get("status") == "repair"

        status_box.update(
            label="查询未完成" if failed else "本次处理已结束",
            state="error" if failed else "complete",
            expanded=False,
        )

        return record

    except APIError:
        status_box.update(
            label="模型请求失败",
            state="error",
        )
        st.error("请检查网络、API Key 或账户余额。")
        st.info(f"任务编号：{thread_id}")
        return None

    except Exception as exc:
        status_box.update(
            label="处理失败",
            state="error",
        )
        st.error(
            f"错误类型：{type(exc).__name__}。"
            "请查看终端中的详细报错。"
        )

        import traceback
        traceback.print_exc()
        return None


def show_chart(frame, run_id):
    numeric_columns = frame.select_dtypes(
        include="number"
    ).columns.tolist()

    dimension_columns = [
        column
        for column in frame.columns
        if column not in numeric_columns
    ]

    if (
        frame.empty
        or not numeric_columns
        or not dimension_columns
    ):
        return

    st.subheader("图表")
    st.caption("根据本次查询返回的数据绘制。")

    left, right = st.columns(2)

    with left:
        dimension = st.selectbox(
            "对比维度",
            dimension_columns,
            key=f"dimension_{run_id}",
        )

    with right:
        metric = st.selectbox(
            "查看指标",
            numeric_columns,
            key=f"metric_{run_id}",
        )

    chart_data = frame[[dimension, metric]].copy()

    if chart_data[dimension].isna().any():
        st.info("维度包含空值，请先调整查询。")
        return

    if chart_data[dimension].duplicated().any():
        st.info("同一维度有多行数据，请先汇总后绘图。")
        return

    if len(chart_data) > 50:
        st.caption("图表仅展示查询结果的前 50 行。")

    st.bar_chart(
        chart_data.head(50).set_index(dimension)
    )


def show_result(record):
    state = record["state"]

    st.caption(f"本次分析问题：{state['question']}")

    st.subheader("分析回答")
    st.markdown(state.get("answer", "没有生成回答。"))

    result = state.get("result", {})

    if result.get("ok"):
        st.subheader("查询结果")

        frame = pd.DataFrame(
            result["rows"],
            columns=result["columns"],
        )
        st.dataframe(frame, hide_index=True)

        if result.get("truncated"):
            st.warning("结果超过返回行数上限，只展示部分记录。")

        show_chart(frame, record["run_id"])

    with st.expander("查看查询 SQL"):
        st.code(
            state.get("sql", "本次没有执行 SQL"),
            language="sql",
        )

    with st.expander("查看检索到的业务规则"):
        for item in state.get("knowledge", []):
            st.markdown(f"**来源：{item['source_id']}**")
            st.text(item["text"])

    st.caption(f"任务编号：{record['run_id']}")

    report = (
        "# 电商经营分析报告\n\n"
        f"原始提问：{record.get('original_question', '')}\n\n"
        f"分析问题：{state['question']}\n\n"
        f"{state.get('answer', '')}\n\n"
        "## 查询 SQL\n\n"
        f"```sql\n{state.get('sql', '')}\n```\n"
    )

    st.download_button(
        "下载 Markdown 报告",
        data=report.encode("utf-8"),
        file_name=f"analysis_{record['run_id']}.md",
        mime="text/markdown",
    )


def main():
    st.set_page_config(
        page_title="电商经营分析助手",
        page_icon="📊",
        layout="wide",
    )

    load_dotenv(PROJECT_ROOT / ".env", override=True)

    st.title("电商经营分析助手")
    st.caption("分析销售、订单和客单价，并提供业务规则来源。")

    previous_context = st.session_state.get(
        "last_successful_context"
    )

    if previous_context:
        st.caption(
            "上次成功分析："
            + previous_context["question"]
        )

        if st.button("清除追问上下文"):
            st.session_state.pop(
                "last_successful_context", None
            )
            st.rerun()

    with st.form("analysis_form"):
        question = st.text_area(
            "你想分析什么？",
            value="2011年10月英国的客单价是多少？",
            height=100,
        )

        use_context = st.checkbox(
            "追问时沿用上次分析条件",
            value=True,
        )

        submitted = st.form_submit_button("开始分析")

    if submitted:
        st.session_state.pop("analysis_record", None)

        model_config = {
            name: os.getenv(name, "").strip()
            for name in [
                "DEEPSEEK_API_KEY",
                "DEEPSEEK_BASE_URL",
                "DEEPSEEK_MODEL",
            ]
        }

        database_file = (
            PROJECT_ROOT / "data" / "ecommerce.db"
        )

        if not question.strip():
            st.warning("请先输入分析问题。")

        elif not all(model_config.values()):
            st.error("模型配置不完整，请检查 .env 文件。")

        elif not database_file.exists():
            st.error("没有找到数据库，请先导入数据。")

        else:
            record = run_analysis(
                question.strip(),
                use_context,
                model_config,
            )

            if record is not None:
                st.session_state["analysis_record"] = record

    record = st.session_state.get("analysis_record")

    if record:
        show_result(record)


if __name__ == "__main__":
    main()