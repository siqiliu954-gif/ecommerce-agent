"""Presentation instructions and lossless Markdown detail splitting."""

DETAIL_HEADING = "### 依据与说明"
ANSWER_RULES = """
回答展示规则（不改变工具使用、事实核验和会话继承规则）：
普通单指标查询：第一句给出日期、国家、指标及结果，随后最多一小段必要口径。
不要给每个简单问题附带成本、利润、广告、完整退款等无关说明。
缺少条件时直接询问缺少的条件；有默认规则的选项不必重复追问。
不支持的问题直接说明缺少什么数据，可用一句话给出替代方案。
比较、复杂分析或资料核对可适当展开；用户明确要求详细说明时满足其要求。
如需列出详细 source_id、query_id、参考网址或补充方法，在正文后另起一行，使用固定标题：
### 依据与说明
标题后放详细依据。没有额外依据时不必使用该标题。正文必须保留会改变结论的重要限制，
例如日期不完整、返回结果被截断、来源冲突或读取失败，不能只藏在依据中。
不要删去真实引用，也不要为满足格式虚构引用、工具结果或核验结论。
"""


def split_answer(answer):
    """Split only the designated heading outside fenced code; never truncate."""
    lines = answer.splitlines(keepends=True)
    offset = 0
    fence = None
    for line in lines:
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and not stripped[len(fence):].strip():
                fence = None
        elif stripped.startswith("```") or stripped.startswith("~~~"):
            char = stripped[0]
            fence = char * (len(stripped) - len(stripped.lstrip(char)))
        elif stripped == DETAIL_HEADING and answer[:offset].strip():
            return answer[:offset].rstrip(), answer[offset + len(line):].strip()
        offset += len(line)
    return answer, ""
