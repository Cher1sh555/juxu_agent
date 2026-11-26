"""知识库加载与切块：按 Markdown 的 ## 小节切，保留出处便于回答溯源。"""
from pathlib import Path


def split_by_section(text: str, max_chars: int = 600) -> list[str]:
    chunks: list[str] = []
    buffer = ""
    for line in text.splitlines(keepends=True):
        if line.startswith("## ") and buffer.strip():
            chunks.append(buffer.strip())
            buffer = line
        else:
            buffer += line
        while len(buffer) > max_chars:
            chunks.append(buffer[:max_chars].strip())
            buffer = buffer[max_chars:]
    if buffer.strip():
        chunks.append(buffer.strip())
    return [c for c in chunks if len(c) >= 20]


def load_folder(folder: Path) -> list[dict]:
    """返回 [{text, source}]，source 为「文件名 > 小节」形式。"""
    items: list[dict] = []
    if not folder.exists():
        return items
    for path in sorted(folder.glob("**/*.md")):
        raw = path.read_text(encoding="utf-8")
        for chunk in split_by_section(raw):
            title = chunk.splitlines()[0].lstrip("# ").strip()
            items.append({"text": chunk, "source": f"{path.stem} > {title}"})
    return items
