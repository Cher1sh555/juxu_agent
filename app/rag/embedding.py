"""本地哈希向量：零依赖、无需向量 API，适合几千条以内的中文知识库原型。"""
import hashlib
import math

from langchain_core.embeddings import Embeddings


class HashingEmbeddings(Embeddings):
    """字符 2-gram 哈希到固定维度再做 L2 归一化。中文短文本召回效果够用。"""

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        clean = "".join(text.split())
        for i in range(len(clean) - 1):
            gram = clean[i:i + 2]
            digest = hashlib.md5(gram.encode("utf-8")).hexdigest()[:8]
            vec[int(digest, 16) % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)
