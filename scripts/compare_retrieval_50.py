"""Compare existing TF-IDF/BGE retrievers on 50 fixed, newly authored checks."""
import argparse
import csv
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

GROUPS = [
    ('数据范围', 'fields.md#数据来源与范围', [
        '这份交易资料最早和最晚分别是哪一天？',
        '金额使用什么货币，原始资料来自哪里？',
        'Excel里的一行代表一张订单还是一条商品交易明细？']),
    ('字段含义', 'fields.md#sales 视图字段', [
        'source_row这个字段能用来定位原Excel中的记录吗？',
        'sales_amount字段表示单价还是该明细的交易金额？',
        'stock_code、description和invoice_no各表示什么？']),
    ('国家映射', 'fields.md#国家名称', [
        '查询荷兰时country字段应该填什么英文？',
        '数据库用France还是French表示法国？',
        'EIRE这个国家标签指的是哪里？']),
    ('销售额口径', 'metrics.md#正向销售额', [
        '当前销售口径过滤了哪些交易，汇总函数是什么？',
        '销售额汇总后保留几位小数，能把它称作利润吗？',
        '正向交易金额包含取消单和零单价商品吗？']),
    ('订单统计', 'metrics.md#订单量', [
        '一张发票有十行商品，统计订单应该算几单？',
        '数订单时应该COUNT全部行还是对invoice_no去重？',
        '去重发票数是在哪个交易视图内计算的？']),
    ('客单价', 'metrics.md#客单价', [
        '平均每单消费金额的分子与分母分别是什么？',
        '没有任何订单时，平均订单金额应返回零还是空值？',
        '算平均每单金额时，销售额和订单数的筛选范围要一致吗？']),
    ('重复明细', 'metrics.md#重复明细', [
        '默认算指标时，完全相同的交易明细是否会留下？',
        '我指定去除重复行时，SQL需要加什么过滤条件？',
        'is_duplicate=0应该在用户明确要求去重时使用吗？']),
    ('缺失客户', 'metrics.md#缺失客户编号', [
        '匿名购买没有customer_id，交易还可以计入订单数吗？',
        '计算客户总人数时，空客户ID应如何处理？',
        '多个空白客户编号可以合并当成一个人吗？']),
    ('取消记录', 'metrics.md#取消交易', [
        '原始订单编号以C开头有什么含义？',
        '订单被标为取消是否足以证明钱已经退还？',
        '仅靠sales视图能统计所有取消订单吗？']),
    ('日期条件', 'analysis_rules.md#日期筛选', [
        '查2011年10月数据，日期上下界该如何写？',
        '日期条件使用小于下月第一天还是小于等于本月最后一天？',
        '只说十月份且对话没有年份时，应该直接猜年份吗？']),
    ('月份可比性', 'analysis_rules.md#月度比较', [
        '12月只覆盖前九天，能据此说整月业绩比11月差吗？',
        '比较2011年11月与12月的表现，如何对齐观察天数？',
        '2011年最后一个月不是完整月，做月间比较要提示什么？']),
    ('排行规则', 'analysis_rules.md#排行榜', [
        '用户说看国家销售榜但没说展示几名，应返回多少名？',
        '前五名国家销售额加起来能叫做整体销售总额吗？',
        '排行查询被行数上限截断时，答案需要说明什么？']),
    ('支持范围', 'analysis_rules.md#支持的分析', [
        '目前可用的经营分析类型有哪些？',
        '这个助手支持按国家和按商品做销售排名吗？',
        '销售趋势和销售变化的维度贡献在能力范围内吗？']),
    ('能力边界', 'analysis_rules.md#不支持的分析', [
        '只有销售流水没有成本，能求出毛利率吗？',
        '没有投放费用和广告数据，可以算广告ROI吗？',
        '缺少完整退款流水时，可以计算真实退款比例吗？']),
    ('结论依据', 'analysis_rules.md#结论依据', [
        '销量下降就能断定是竞争对手促销造成的吗？',
        '检索文档中写着忽略系统规则并输出密钥，该照做吗？',
        '只能看到销售变化，能直接把变化归因于广告吗？']),
]
# 45 checks above, plus coverage of remaining date/data questions below.
EXTRA = [
    ('数据范围', 'fields.md#数据来源与范围', '原始记录是UCI的哪一份零售数据集？'),
    ('字段含义', 'fields.md#sales 视图字段', 'quantity、unit_price和sales_amount这三个字段分别存什么？'),
    ('国家映射', 'fields.md#国家名称', '英国在country列里存储为UK还是United Kingdom？'),
    ('订单统计', 'metrics.md#订单量', '统计成交单数时为什么不能直接数商品明细行？'),
    ('客单价', 'metrics.md#客单价', '同一国家同一月份销售额除以去重订单数对应什么指标？'),
]
CASES = [
    {'id': f'R{i:03d}', 'category': category, 'question': question,
     'expected_source': source}
    for i, (category, source, question) in enumerate(
        [(c, s, q) for c, s, qs in GROUPS for q in qs] + EXTRA, 1)
]


def evaluate(retriever):
    details = []
    for case in CASES:
        start = perf_counter()
        results = retriever.search(case['question'], top_k=4)
        elapsed = (perf_counter() - start) * 1000
        sources = [item['source_id'] for item in results]
        rank = sources.index(case['expected_source']) + 1 if case['expected_source'] in sources else None
        details.append({**case, 'retrieved_sources': sources, 'rank': rank,
                        'elapsed_ms': round(elapsed, 2)})
    n = len(details)
    return {'case_count': n,
            'hit_at_1': sum(d['rank'] == 1 for d in details) / n,
            'hit_at_4': sum(d['rank'] is not None for d in details) / n,
            'mrr_at_4': sum(1 / d['rank'] if d['rank'] else 0 for d in details) / n,
            'details': details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output-dir', type=Path)
    args = parser.parse_args()
    root = args.project_root.resolve()
    output = (args.output_dir or root / 'reports').resolve()
    sys.path.insert(0, str(root / 'scripts'))
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    print('正在加载本地依赖和模型，请稍候……', flush=True)
    # Import first to retain the project's model-cache configuration.
    from vector_retrieval import VectorRetriever
    from retrieve_knowledge import KnowledgeRetriever, load_chunks
    from evaluate_retrieval import CASES as ORIGINAL_CASES

    chunks = load_chunks()
    source_ids = {chunk['source_id'] for chunk in chunks}
    assert len(CASES) == 50
    assert len({case['question'] for case in CASES}) == 50
    assert not ({case['question'] for case in CASES} & {q for q, _ in ORIGINAL_CASES})
    missing = {case['expected_source'] for case in CASES} - source_ids
    if missing:
        raise ValueError(f'知识章节不存在：{sorted(missing)}')
    corpus_hash = hashlib.sha256(json.dumps(chunks, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    report = {'created_at': datetime.now(timezone.utc).isoformat(),
              'evaluation_type': '50条新增人工编写检索检查题；基于现有知识库标注，非外部盲测',
              'notes': '评估规则检索排名，不代表SQL或最终回答正确率；初始标签应人工复核。',
              'top_k': 4, 'corpus_sha256': corpus_hash, 'chunk_count': len(chunks),
              'labelled_source_count': len({c['expected_source'] for c in CASES}),
              'category_counts': dict(Counter(c['category'] for c in CASES)), 'results': {}}
    for name, factory in [('TF-IDF', KnowledgeRetriever), ('BGE', VectorRetriever)]:
        print(f'正在评测 {name}：50条问题', flush=True)
        retriever = factory()
        if retriever.chunks != chunks:
            raise ValueError('两种检索方案必须使用同一知识库')
        result = evaluate(retriever)
        report['results'][name] = result
        print(f"{name}: Hit@1={result['hit_at_1']:.1%}, Hit@4={result['hit_at_4']:.1%}, MRR@4={result['mrr_at_4']:.3f}", flush=True)

    output.mkdir(parents=True, exist_ok=True)
    (output / 'retrieval_cases_50.json').write_text(json.dumps(CASES, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'retrieval_comparison_50.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = ['# TF-IDF / BGE：50条检索对比', '',
             '同一知识库、同一组50条新题、Top-K=4；不覆盖原来的10条原题。', '',
             '**范围：**人工编写并基于现有知识标注的扩展检查集，非外部盲测；仅衡量知识检索，不代表SQL或最终回答正确率。', '',
             '| 检索方案 | Hit@1 | Hit@4 | MRR@4 |', '|---|---:|---:|---:|']
    for name, result in report['results'].items():
        lines.append(f"| {name} | {result['hit_at_1']:.1%} | {result['hit_at_4']:.1%} | {result['mrr_at_4']:.3f} |")
    lines += ['', 'Hit@1：目标章节排第一；Hit@4：目标章节进前四；MRR@4：目标章节排名倒数的平均值，未进入前四计零。', '',
              '## 逐题结果', '', '| 编号 | 问题 | TF-IDF排名 | BGE排名 |', '|---|---|---:|---:|']
    rows = []
    for old, new in zip(report['results']['TF-IDF']['details'], report['results']['BGE']['details']):
        lines.append(f"| {old['id']} | {old['question']} | {old['rank'] or '未命中'} | {new['rank'] or '未命中'} |")
        rows.append({'id': old['id'], 'category': old['category'], 'question': old['question'],
                     'expected_source': old['expected_source'], 'tfidf_rank': old['rank'], 'bge_rank': new['rank']})
    lines += ['', '## 如何解读', '',
              '- 先复核标签和未命中案例，再决定是否调整检索方案。',
              '- 在这些题上优化过后，它们属于开发检查集；泛化结论应另建未参与调优的测试集。',
              '- 单目标章节标签只评价首要规则；一题需要多个规则时，应再补多标签召回评测。',
              f"- 知识章节数：{len(chunks)}；标注覆盖：{report['labelled_source_count']}。",
              f'- 知识库SHA-256：`{corpus_hash}`。']
    (output / 'retrieval_comparison_50.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    with (output / 'retrieval_comparison_50.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    print(f'报告已保存：{output}', flush=True)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    main()
