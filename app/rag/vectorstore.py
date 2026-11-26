"""向量库：每个场景一个独立 JSON 索引，实现「场景隔离」，从结构上防跨域串答案。"""
import json
from pathlib import Path

from app.config import settings
from app.llm import get_embeddings
from app.rag.loader import load_folder


def index_path(scene: str) -> Path:
    return settings.index_dir / f"{scene}.json"


def build_index(scene: str, folder: Path) -> int:
    items = load_folder(folder)
    if not items:
        return 0
    vectors = get_embeddings().embed_documents([i["text"] for i in items])
    for item, vec in zip(items, vectors):
        item["vector"] = vec
    index_path(scene).parent.mkdir(parents=True, exist_ok=True)
    index_path(scene).write_text(
        json.dumps(items, ensure_ascii=False), encoding="utf-8"
    )
    return len(items)


def load_index(scene: str) -> list[dict]:
    path = index_path(scene)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def search(scene: str, query: str, k: int = 4) -> list[dict]:
    """余弦相似度暴力检索：几千条量级完全够用，换 pgvector / Chroma 只需替换本函数。"""
    items = load_index(scene)
    if not items:
        return []
    q = get_embeddings().embed_query(query)
    scored = []
    for item in items:
        v = item["vector"]
        scored.append((sum(a * b for a, b in zip(q, v)), item))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [{**item, "score": score} for score, item in scored[:k]]
