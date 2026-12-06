"""TF-IDF + BGE retrieval with reciprocal rank fusion (RRF)."""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path


def fuse_rankings(keyword_results, vector_results, top_k=4, rrf_k=60):
    """Fuse two ranked lists by source_id; raw similarity scores are not added."""
    if not isinstance(top_k, int) or not 1 <= top_k <= 10:
        raise ValueError('top_k 必须是1～10之间的整数')
    if rrf_k <= 0:
        raise ValueError('rrf_k 必须大于0')
    candidates = {}
    for method, results in [('tfidf', keyword_results), ('bge', vector_results)]:
        seen = set()
        for rank, item in enumerate(results, 1):
            source = item['source_id']
            if source in seen:
                continue
            seen.add(source)
            if source not in candidates:
                candidates[source] = {'item': item, 'score': 0.0, 'ranks': {}}
            entry = candidates[source]
            entry['score'] += 1.0 / (rrf_k + rank)
            entry['ranks'][method] = rank
    # Deterministic ties: best individual rank, then source_id.
    ordered = sorted(candidates.values(), key=lambda x: (
        -x['score'], min(x['ranks'].values()), x['item']['source_id']))
    return [{**x['item'], 'score': round(x['score'], 8),
             'retrieval_method': 'hybrid_rrf', 'component_ranks': x['ranks']}
            for x in ordered[:top_k]]


class HybridRetriever:
    def __init__(self, keyword=None, vector=None, candidate_k=8, rrf_k=60):
        if not isinstance(candidate_k, int) or not 1 <= candidate_k <= 10:
            raise ValueError('candidate_k 必须是1～10之间的整数')
        if rrf_k <= 0:
            raise ValueError('rrf_k 必须大于0')
        if keyword is None or vector is None:
            # Import vector module first: it configures the D-drive model cache.
            from vector_retrieval import get_vector_retriever
            from retrieve_knowledge import KnowledgeRetriever
            keyword = keyword if keyword is not None else KnowledgeRetriever()
            vector = vector if vector is not None else get_vector_retriever()
        if keyword.chunks != vector.chunks:
            raise ValueError('两路检索必须使用同一批知识章节')
        self.keyword = keyword
        self.vector = vector
        self.chunks = keyword.chunks
        self.candidate_k = candidate_k
        self.rrf_k = rrf_k

    def search(self, question, top_k=4):
        if not isinstance(top_k, int) or not 1 <= top_k <= 10:
            raise ValueError('top_k 必须是1～10之间的整数')
        if not question.strip():
            return []
        depth = max(self.candidate_k, top_k)
        return fuse_rankings(self.keyword.search(question, top_k=depth),
                             self.vector.search(question, top_k=depth),
                             top_k=top_k, rrf_k=self.rrf_k)


@lru_cache(maxsize=1)
def get_hybrid_retriever():
    return HybridRetriever()


def run_comparison(root, output):
    from vector_retrieval import get_vector_retriever
    from retrieve_knowledge import KnowledgeRetriever
    from compare_retrieval_50 import CASES, evaluate

    print('正在加载本地模型；本次不调用大模型API……', flush=True)
    keyword = KnowledgeRetriever()
    vector = get_vector_retriever()
    hybrid = HybridRetriever(keyword, vector, candidate_k=8, rrf_k=60)
    if len(CASES) != 50 or len({c['question'] for c in CASES}) != 50:
        raise ValueError('需要原来的50条不重复问题')
    ids = {c['source_id'] for c in hybrid.chunks}
    if {c['expected_source'] for c in CASES} - ids:
        raise ValueError('评测标签与当前知识库不一致')
    report = {
        'created_at': datetime.now(timezone.utc).isoformat(),
        'evaluation_type': '同一50条人工编写检索检查题的三方案对比',
        'notes': '仅衡量规则检索；已用于方案比较的题不能当作未参与调优的外部盲测。',
        'corpus_sha256': hashlib.sha256(json.dumps(
            hybrid.chunks, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        'rrf_k': 60, 'candidates_per_method': 8, 'final_top_k': 4,
        'results': {},
    }
    for name, retriever in [('TF-IDF', keyword), ('BGE', vector), ('Hybrid-RRF', hybrid)]:
        print(f'正在评测 {name}：50条问题', flush=True)
        result = evaluate(retriever)
        report['results'][name] = result
        print(f"{name}: Hit@1={result['hit_at_1']:.1%}, "
              f"Hit@4={result['hit_at_4']:.1%}, MRR@4={result['mrr_at_4']:.3f}", flush=True)
    output.mkdir(parents=True, exist_ok=True)
    target = output / 'retrieval_hybrid_comparison_50.json'
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = ['# TF-IDF / BGE / RRF：50题对比', '',
             '同一知识库、同一组50题。混合方案两路各取前8名，RRF参数60，最终返回4条。', '',
             '| 方案 | Hit@1 | Hit@4 | MRR@4 |', '|---|---:|---:|---:|']
    for name, result in report['results'].items():
        lines.append(f"| {name} | {result['hit_at_1']:.1%} | {result['hit_at_4']:.1%} | {result['mrr_at_4']:.3f} |")
    lines += ['', '## 逐题排名', '',
              '| 编号 | 问题 | TF-IDF | BGE | 混合 |', '|---|---|---:|---:|---:|']
    results = report['results']
    for a, b, c in zip(results['TF-IDF']['details'], results['BGE']['details'],
                       results['Hybrid-RRF']['details']):
        lines.append(f"| {a['id']} | {a['question']} | {a['rank'] or '未命中'} | {b['rank'] or '未命中'} | {c['rank'] or '未命中'} |")
    lines += ['', '## 解读边界', '',
              '- 融合依据是排名，不是直接相加TF-IDF和BGE的相似度。',
              '- 比较排名和失败案例后再决定是否接入网页；混合检索不保证优于单路。',
              '- 这组题属于人工编写的开发检查集；检索命中不代表最终回答正确。',
              '- 混合方案使用更大的候选池，本报告不单独证明收益来自融合本身。']
    md = output / 'retrieval_hybrid_comparison_50.md'
    md.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'完整数据：{target}\n可读报告：{md}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evaluate', action='store_true', help='三组检索方案做50题对比')
    parser.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output-dir', type=Path)
    args = parser.parse_args()
    root = args.project_root.resolve()
    sys.path.insert(0, str(root / 'scripts'))
    print('正在加载本地依赖，请稍候……', flush=True)
    if args.evaluate:
        run_comparison(root, (args.output_dir or root / 'reports').resolve())
    else:
        retriever = get_hybrid_retriever()
        question = input('请输入检索问题：').strip()
        print(json.dumps(retriever.search(question), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    main()
