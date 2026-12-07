"""集中配置：所有敏感信息通过 .env 注入，不写死在代码里。"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings:
    def __init__(self) -> None:
        # 大模型：DeepSeek / 豆包 / 任何 OpenAI 兼容接口都可直接接
        self.llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
        self.llm_api_key: str = os.getenv("LLM_API_KEY", "")
        self.llm_model: str = os.getenv("LLM_MODEL", "deepseek-chat")
        # 官方价（元 / 千 tokens），默认 0 表示不估算花费；按需在 .env 配 LLM_PRICE_PER_1K
        self.llm_price_per_1k: float = float(os.getenv("LLM_PRICE_PER_1K", "0") or 0)

        # 向量：留空则走本地哈希向量（零依赖、免 API 额度）
        self.embed_model: str = os.getenv("EMBED_MODEL", "")
        self.rag_top_k: int = int(os.getenv("RAG_TOP_K", "4"))

        # 视觉模型（可选）：配置后上传图片会自动转成文字描述，主模型才能"读到"图。
        # 留空则只标记"图片未解析"，并在提问时明确拒绝猜测图片内容。
        self.vision_base_url: str = os.getenv("VISION_BASE_URL", "")
        self.vision_api_key: str = os.getenv("VISION_API_KEY", "")
        self.vision_model: str = os.getenv("VISION_MODEL", "")
        self.vision_timeout: float = float(os.getenv("VISION_TIMEOUT", "20"))

        self.data_dir: Path = BASE_DIR / "data"
        self.knowledge_dir: Path = self.data_dir / "knowledge"
        self.index_dir: Path = self.data_dir / "index"
        self.frontend_dir: Path = BASE_DIR / "frontend"


settings = Settings()
