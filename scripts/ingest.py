"""建索引脚本：python -m scripts.ingest

改了 data/knowledge 下的 md 后重跑一次即可。
"""
from app.config import settings
from app.rag.vectorstore import build_index

KB_DIRS = {
    "meal": settings.knowledge_dir / "meal",
    "travel": settings.knowledge_dir / "travel",
    "repair": settings.knowledge_dir / "repair",
    "contract": settings.knowledge_dir / "contract",
}


def main() -> None:
    total = 0
    for kb, folder in KB_DIRS.items():
        count = build_index(kb, folder)
        total += count
        print(f"[{kb:8}] 切块 {count} 条 ← {folder}")
    print(f"完成，共 {total} 条，索引目录：{settings.index_dir}")


if __name__ == "__main__":
    main()
