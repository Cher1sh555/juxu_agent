"""场景 → 知识库映射：各场景节点只能检索自己白名单内的库，跨域幻觉被结构性掐断。"""
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict

from app.config import settings
from app.rag.vectorstore import search

# 五个场景各自的库；schedule 暂不接知识库（靠模型推理即可）
SCENE_KB = {
    "meal": "meal",
    "pack": "travel",
    "repair": "repair",
    "doc": "contract",
}


class SceneRetriever(BaseRetriever):
    scene: str
    k: int = 4
    model_config = ConfigDict(arbitrary_types_allowed=True)

    def _get_relevant_documents(self, query: str, *, run_manager=None) -> list[Document]:
        kb = SCENE_KB.get(self.scene)
        if not kb:
            return []
        hits = search(kb, query, self.k)
        return [
            Document(
                page_content=h["text"],
                metadata={"source": h["source"], "score": round(h["score"], 4)},
            )
            for h in hits
        ]


def get_retriever(scene: str, k: int | None = None) -> SceneRetriever:
    return SceneRetriever(scene=scene, k=k or settings.rag_top_k)
