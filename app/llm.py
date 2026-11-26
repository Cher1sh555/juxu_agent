"""大模型 / 向量模型统一出口：换供应商只改 .env，不动代码。

说明：DeepSeek / 豆包 这类 OpenAI 兼容接口，with_structured_output 默认走的
json_schema response_format 会返回 400 "This response_format type is unavailable now"。
因此所有结构化输出统一走 json_mode + 提示词里注入 schema 本身（schema_hint），
由本地 Pydantic 再解析一次 —— 这是实测后唯一能稳定工作的路径。
"""
import json

from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from app.config import settings
from app.rag.embedding import HashingEmbeddings


def get_llm(temperature: float = 0.0) -> ChatOpenAI:
    if not settings.llm_api_key:
        raise RuntimeError("未配置 LLM_API_KEY，请在项目根目录 .env 中填写后重试")
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        temperature=temperature,
        request_timeout=20,   # 单次请求硬上限 20s，超时由调用方按可重试错误处理
        max_retries=1,        # 客户端层只重试 1 次，避免单次 35s 拖垮体验
    )


def get_structured_llm(schema, temperature: float = 0.0):
    """对任意 Pydantic schema 返回一个带结构化输出能力的 LLM，走 json_mode。

    注意：模型侧不会收到 response_format(json_schema)，需配合 schema_hint(schema)
    把 schema 本身注入 SystemMessage，再由本地 Pydantic 解析。
    """
    return get_llm(temperature=temperature).with_structured_output(schema, method="json_mode")


def schema_hint(schema) -> str:
    """拼一段提示，把 schema 的 JSON Schema 直接塞给模型，强制遵守。

    用法：SystemMessage(content=load_prompt(x) + schema_hint(schema))
    """
    return (
        "\n# 输出格式（必须严格遵守）\n"
        "只输出一个 JSON 对象，不要解释文字、不要 Markdown 代码块，"
        "字段与层级必须严格符合以下 JSON Schema，不得新增字段或改变类型：\n"
        + json.dumps(schema.model_json_schema(), ensure_ascii=False, indent=2)
    )


def get_embeddings():
    """有 EMBED_MODEL 用在线向量；没有就用本地哈希向量，保证项目开箱能跑。"""
    if settings.embed_model:
        return OpenAIEmbeddings(
            model=settings.embed_model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            check_embedding_ctx_length=False,
        )
    return HashingEmbeddings(dim=512)
