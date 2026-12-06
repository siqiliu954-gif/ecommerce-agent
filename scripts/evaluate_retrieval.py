import json
from pathlib import Path

from retrieve_knowledge import KnowledgeRetriever


PROJECT_ROOT = Path(__file__).resolve().parents[1]

# 初始开发检查集：每个问题指定一个应召回的知识段落
CASES = [
    ("客单价怎么算？", "metrics.md#客单价"),
    ("订单量怎么统计？", "metrics.md#订单量"),
    ("没有客户编号的交易能算销售额吗？",
     "metrics.md#缺失客户编号"),
    ("重复明细要不要排除？", "metrics.md#重复明细"),
    ("销售额是净销售额吗？", "metrics.md#正向销售额"),
    ("2011年12月能和完整的11月直接比较吗？",
     "analysis_rules.md#月度比较"),
    ("可以计算商品利润吗？", "analysis_rules.md#不支持的分析"),
    ("英国在数据中叫什么？", "fields.md#国家名称"),
    ("排行榜默认展示多少名？", "analysis_rules.md#排行榜"),
    ("取消交易就是完成退款吗？", "metrics.md#取消交易"),
]


def main():
    retriever = KnowledgeRetriever()
    available_ids = {
        chunk["source_id"] for chunk in retriever.chunks
    }

    for _, expected in CASES:
        if expected not in available_ids:
            raise ValueError(f"知识段落不存在：{expected}")

    details = []

    for question, expected in CASES:
        results = retriever.search(question, top_k=4)
        sources = [item["source_id"] for item in results]

        rank = (
            sources.index(expected) + 1
            if expected in sources
            else None
        )

        details.append({
            "question": question,
            "expected_source": expected,
            "retrieved_sources": sources,
            "rank": rank,
        })

        label = f"第 {rank} 名命中" if rank else "前四名未命中"
        print(f"{label}：{question}")

    total = len(details)

    metrics = {
        "case_count": total,
        "hit_at_1": sum(
            item["rank"] == 1 for item in details
        ) / total,
        "hit_at_4": sum(
            item["rank"] is not None for item in details
        ) / total,
        "mrr_at_4": sum(
            1 / item["rank"] if item["rank"] else 0
            for item in details
        ) / total,
    }

    report = {
        "retriever": "TF-IDF 字符片段检索",
        "evaluation_type": "初始开发检查集",
        "metrics": metrics,
        "details": details,
    }

    report_file = (
        PROJECT_ROOT / "reports" / "retrieval_baseline.json"
    )
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\n第一名命中率：{metrics['hit_at_1']:.0%}")
    print(f"前四名命中率：{metrics['hit_at_4']:.0%}")
    print(f"MRR@4：{metrics['mrr_at_4']:.3f}")
    print(f"报告已保存：{report_file}")


if __name__ == "__main__":
    main()