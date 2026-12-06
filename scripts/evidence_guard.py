"""Deterministic checks for missing SQL evidence and fabricated query references.

This is a targeted guard, not a semantic proof that every claim is correct.
"""
import re


def evidence_issue(answer, calls):
    successful = [call.get('result', {}) for call in calls
                  if call.get('name') == 'query_sales' and call.get('result', {}).get('ok') is True]
    valid_ids = {str(result['query_id']) for result in successful if result.get('query_id')}
    cited_ids = set(re.findall(r'\bq\d+\b', answer, flags=re.IGNORECASE))
    unknown = {value for value in cited_ids if value.lower() not in {x.lower() for x in valid_ids}}
    if unknown:
        return {'code': 'unknown_query_id', 'invalid_ids': sorted(unknown), 'valid_ids': sorted(valid_ids)}
    if successful:
        return None
    metric = re.search(r'订单量|订单数|销售额|客单价|营收|利润|\b(?:orders|revenue|sales|aov)\b', answer, re.I)
    value = re.search(r'(?:为|是|达到|合计|约|=|:|：)\s*(?:\*\*)?\s*[£￥$]?\s*[-+]?\d', answer)
    unit = re.search(r'\d[\d,.]*(?:\*\*)?\s*(?:单|英镑|GBP|元|笔)', answer, re.I)
    just_number = re.fullmatch(r'\s*\**[£￥$]?\s*[-+]?\d[\d,.]*\s*\**\s*', answer)
    if just_number or (metric and (value or unit)):
        return {'code': 'missing_sql_evidence', 'valid_ids': []}
    return None


def feedback(issue):
    return ('程序证据校验未通过：' + str(issue) + '。刚才的草稿不能作为事实或会话记忆。'
            '本轮内部销售数值必须实际调用 query_sales 查询，不得使用模型常识或猜测。'
            'query_id 只允许引用本轮成功工具结果，不能继承历史 q1/q2 或自行编造。'
            '请按用户的真实国家、日期和指标重新选择工具；不能改变筛选范围来凑答案。'
            '如果无法查询，就说明缺少证据，不要提供猜测数字。')
