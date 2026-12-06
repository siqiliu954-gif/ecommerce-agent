import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from workflow_agent import build_workflow


def model_reply(sql):
    """构造一个预设模型回复，仅供本次测试。"""
    content = json.dumps({
        "status": "query",
        "message": "纠错分支测试",
        "sql": sql,
    }, ensure_ascii=False)

    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content=content),
            )
        ]
    )


def main():
    bad_sql = """
        SELECT SUM(missing_amount)
        FROM sales
        WHERE country = 'France'
          AND invoice_date >= '2011-10-01'
          AND invoice_date < '2011-11-01'
    """

    good_sql = """
        SELECT ROUND(SUM(sales_amount), 2) AS sales_amount
        FROM sales
        WHERE country = 'France'
          AND invoice_date >= '2011-10-01'
          AND invoice_date < '2011-11-01'
    """

    fake_client = MagicMock()
    fake_client.chat.completions.create.side_effect = [
        model_reply(bad_sql),
        model_reply(good_sql),
    ]

    # 模拟 SDK 的 with 上下文，阻止真实 API 调用
    fake_openai = MagicMock()
    fake_openai.return_value.__enter__.return_value = fake_client

    config = {
        "DEEPSEEK_API_KEY": "local-test-only",
        "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
        "DEEPSEEK_MODEL": "local-test",
    }

    with (
        patch("workflow_agent.OpenAI", fake_openai),
        patch(
            "workflow_agent.summarize_result",
            return_value="测试总结：查询已成功。",
        ) as summary_mock,
    ):
        workflow = build_workflow(config)
        final_state = workflow.invoke({
            "question": "2011年10月法国的正向销售额是多少？",
            "attempts": 0,
            "error": "",
        })

    if final_state.get("attempts") != 2:
        raise AssertionError("没有按预期进行两次 SQL 尝试")

    if final_state.get("status") != "done":
        raise AssertionError("工作流没有成功结束")

    result = final_state.get("result", {})
    if not result.get("ok"):
        raise AssertionError("修正后的数据库查询失败")

    if result.get("rows") != [[33485.45]]:
        raise AssertionError(f"查询结果不符合预期：{result}")

    if fake_client.chat.completions.create.call_count != 2:
        raise AssertionError("模型调用次数不符合预期")

    # 确认第二次生成 SQL 时确实收到了第一次的错误
    calls = fake_client.chat.completions.create.call_args_list
    second_payload = json.loads(
        calls[1].kwargs["messages"][1]["content"]
    )

    if "missing_amount" not in second_payload.get(
        "execution_error", ""
    ):
        raise AssertionError("数据库错误没有传给修正步骤")

    if summary_mock.call_count != 1:
        raise AssertionError("总结步骤调用次数不符合预期")

    # 第二个场景：两次都返回错误 SQL，验证重试上限
    print("\n--- 开始验证连续失败时的停止机制 ---")

    failing_client = MagicMock()
    failing_client.chat.completions.create.side_effect = [
        model_reply(bad_sql),
        model_reply(bad_sql),
    ]

    failing_openai = MagicMock()
    failing_openai.return_value.__enter__.return_value = (
        failing_client
    )

    with (
        patch("workflow_agent.OpenAI", failing_openai),
        patch("workflow_agent.summarize_result") as no_summary,
    ):
        workflow = build_workflow(config)
        failed_state = workflow.invoke({
            "question": "2011年10月法国的正向销售额是多少？",
            "attempts": 0,
            "error": "",
        })

    if failed_state.get("attempts") != 2:
        raise AssertionError("连续失败时尝试次数不正确")

    if failed_state.get("result", {}).get("ok") is not False:
        raise AssertionError("错误查询被误判为成功")

    if failing_client.chat.completions.create.call_count != 2:
        raise AssertionError("未按两次尝试上限停止")

    if no_summary.called:
        raise AssertionError("查询失败后不应生成分析总结")

    print("停止机制测试通过：两次失败后结束，未生成总结。")

    print("\n测试通过：")
    print("- 第一次 SQL 出错")
    print("- 错误传回生成步骤")
    print("- 第二次 SQL 查询成功")
    print("- 总结步骤只执行一次")
    print("- 没有调用真实模型 API")


if __name__ == "__main__":
    main()