import json
from pathlib import Path


from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


PROJECT_ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_DIR = PROJECT_ROOT / "knowledge"


def load_chunks():
    """按 Markdown 二级标题切分，保留文件和章节来源。"""
    chunks = []

    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8-sig")
        header = []
        section = None
        body = []

        def add_chunk():
            if section and any(line.strip() for line in body):
                chunks.append({
                    "source_id": f"{path.name}#{section}",
                    "file": path.name,
                    "section": section,
                    "text": "\n".join(
                        header + [f"## {section}"] + body
                    ).strip(),
                })

        for line in text.splitlines():
            if line.startswith("## "):
                add_chunk()
                section = line[3:].strip()
                body = []
            elif section is None:
                header.append(line)
            else:
                body.append(line)

        add_chunk()

    if not chunks:
        raise ValueError("没有找到知识段落，请检查 knowledge 下的文档")

    return chunks


class KnowledgeRetriever:
    def __init__(self):
        self.chunks = load_chunks()

        # 中文使用连续字符片段匹配，不依赖空格分词
        self.vectorizer = TfidfVectorizer(
            analyzer="char",
            ngram_range=(2, 4),
            lowercase=True,
        )
        self.matrix = self.vectorizer.fit_transform(
            chunk["text"] for chunk in self.chunks
        )

    def search(self, question, top_k=4):
        if not question.strip():
            return []

        if not 1 <= top_k <= 10:
            raise ValueError("top_k 必须在 1～10 之间")

        query_vector = self.vectorizer.transform([question])
        scores = cosine_similarity(
            query_vector, self.matrix
        ).ravel()

        ranked_indices = sorted(
            range(len(scores)),
            key=lambda index: (-float(scores[index]), index),
        )

        results = []
        for index in ranked_indices:
            if scores[index] <= 0:
                continue

            results.append({
                **self.chunks[index],
                "score": round(float(scores[index]), 4),
            })

            if len(results) >= top_k:
                break

        return results


if __name__ == "__main__":
    retriever = KnowledgeRetriever()
    print(f"已加载 {len(retriever.chunks)} 个知识段落")

    question = input("请输入检索问题：").strip()
    results = retriever.search(question)

    if not results:
        print("未找到匹配段落，不应据此编造业务规则。")
    else:
        print(json.dumps(results, ensure_ascii=False, indent=2))