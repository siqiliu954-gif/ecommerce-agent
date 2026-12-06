import json
import os
from pathlib import Path
from functools import lru_cache

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = PROJECT_ROOT / "models"
HF_DIR = MODEL_DIR / "huggingface"
MODEL_REVISION = "7999e1d3359715c523056ef9478215996d62a620"
MODEL_SNAPSHOT = (HF_DIR / "hub" / "models--BAAI--bge-small-zh-v1.5" /
                  "snapshots" / MODEL_REVISION)

os.environ["HF_HOME"] = str(HF_DIR)
os.environ["HF_HUB_CACHE"] = str(HF_DIR / "hub")
os.environ["TORCH_HOME"] = str(MODEL_DIR / "torch")

from sentence_transformers import SentenceTransformer
from retrieve_knowledge import load_chunks


class VectorRetriever:
    def __init__(self):
        self.chunks = load_chunks()

        print("正在从本地缓存加载向量模型……")
        self.model = SentenceTransformer(
            str(MODEL_SNAPSHOT),
            device="cpu",
            cache_folder=str(HF_DIR / "hub"),
            local_files_only=True,
        )

        print("正在对知识段落进行向量化……")
        self.vectors = self.model.encode(
            [item["text"] for item in self.chunks],
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )

    def search(self, question, top_k=4):
        if not question.strip():
            return []

        if not 1 <= top_k <= 10:
            raise ValueError("top_k 必须在 1～10 之间")

        # 查询加检索指令，知识段落不加
        query = "为这个句子生成表示以用于检索相关文章：" + question

        query_vector = self.model.encode(
            [query],
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )[0]

        # 归一化向量的点积等于余弦相似度
        scores = self.vectors @ query_vector

        ranked = sorted(
            range(len(scores)),
            key=lambda index: (-float(scores[index]), index),
        )[:top_k]

        return [
            {
                **self.chunks[index],
                "score": round(float(scores[index]), 4),
            }
            for index in ranked
        ]

@lru_cache(maxsize=1)
def get_vector_retriever():
    """同一个进程中复用模型和知识向量。"""
    return VectorRetriever()
if __name__ == "__main__":
    retriever = VectorRetriever()
    question = input("请输入检索问题：").strip()

    print(json.dumps(
        retriever.search(question),
        ensure_ascii=False,
        indent=2,
    ))
