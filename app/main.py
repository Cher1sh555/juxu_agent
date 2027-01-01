"""启动入口：uvicorn app.main:app --reload"""
import base64
import json
import logging
import mimetypes
import quopri
import re
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.api.chat import chat_stream
from app.api.chat import router as chat_router
from app.api.memory import router as memory_router
from app.config import settings

logger = logging.getLogger("juxu.api")

app = FastAPI(title="居序Agent", description="日常生活多事务统筹 Agent")

# 附件：文本类后缀才抽取正文；图片只落盘，零新增依赖
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".log"}
MAX_FILE_BYTES = 10 * 1024 * 1024
TEXT_LIMIT = 4000
_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_MIME_WORD_RE = re.compile(r"=\?([^?]+)\?([BbQq])\?([^?]*)\?=")


def _uploads_root() -> Path:
    return settings.data_dir / "uploads"


# 只读知识库：data/kb/*.json，首次读取后常驻内存
_KB_DIR = settings.data_dir / "kb"
_KB_CACHE: dict[str, dict] = {}


def _load_kb_file(name: str) -> dict:
    """读取知识库 JSON；文件缺失或结构损坏一律抛 500，不静默返回空数组。"""
    path = _KB_DIR / f"{name}.json"
    if not path.is_file():
        raise HTTPException(status_code=500, detail=f"知识库文件不存在：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=f"知识库文件读取失败：{path}（{exc}）")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise HTTPException(status_code=500, detail=f"知识库文件结构不合法：{path}")
    return data


def _kb(name: str) -> dict:
    """按名取知识库；首次访问读盘并缓存，之后全部走内存。"""
    if name not in _KB_CACHE:
        _KB_CACHE[name] = _load_kb_file(name)
    return _KB_CACHE[name]


@app.on_event("startup")
def _warm_kb_cache() -> None:
    """启动时预热知识库；失败只记日志，接口访问时会给出明确的 500。"""
    for name in ("recipes", "appliances"):
        try:
            _kb(name)
        except HTTPException:
            logger.warning("知识库预热失败：%s", name, exc_info=True)


def _disp_param(text: str, key: str) -> str:
    """从 Content-Disposition 里取参数，兼容带引号与不带引号两种写法。

    浏览器 FormData 发的是 name="files"；.NET HttpClient 发的是 name=files，
    只认引号写法会导致后者一律解析失败。
    """
    m = re.search(r'(?:^|;)\s*' + key + r'=(?:"([^"]*)"|([^;]*))', text)
    if not m:
        return ""
    val = m.group(1) if m.group(1) is not None else (m.group(2) or "")
    return val.strip()


def _decode_mime_word(name: str) -> str:
    """解码 RFC 2047 文件名（=?utf-8?B?xxx?=）。

    浏览器 FormData 一般直接发 UTF-8 原始文件名，用不到这段；
    部分客户端（如 .NET HttpClient）会把非 ASCII 文件名编码成这种形式。
    """
    m = _MIME_WORD_RE.search(name or "")
    if not m:
        return name
    charset, enc, payload = m.group(1), m.group(2).upper(), m.group(3)
    try:
        raw = base64.b64decode(payload) if enc == "B" else quopri.decodestring(payload.encode())
        return raw.decode(charset, errors="replace")
    except (ValueError, LookupError):
        return name


def _describe_image(path: Path, mime: str) -> str:
    """用可选的视觉模型把图片转成文字描述；未配置或失败时返回空串。

    主模型（DeepSeek）是纯文本的，图片必须先转成文字它才"看得到"。
    这里走任何 OpenAI 兼容的视觉接口（豆包 / 通义 / 智谱 glm-4v-flash 等）。
    """
    if not (settings.vision_api_key and settings.vision_base_url and settings.vision_model):
        return ""
    try:
        from openai import OpenAI

        b64 = base64.b64encode(path.read_bytes()).decode()
        client = OpenAI(
            api_key=settings.vision_api_key,
            base_url=settings.vision_base_url,
            timeout=settings.vision_timeout,
            max_retries=0,
        )
        resp = client.chat.completions.create(
            model=settings.vision_model,
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "用中文客观描述这张图片。若是文档、截图或票据，"
                            "请完整抄录其中的关键文字、数字、日期；"
                            "若是物品、菜品或场景，说明看到的具体对象。"
                            "只描述确实看到的内容，不要推测未出现的信息。300 字以内。"
                        ),
                    },
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ],
            }],
            max_tokens=500,
        )
        return (resp.choices[0].message.content or "").strip()[:2000]
    except Exception:
        logger.warning("图片描述失败：%s", path.name, exc_info=True)
        return ""


def _parse_multipart(body: bytes, content_type: str) -> list[dict]:
    """标准库解析 multipart/form-data（环境未装 python-multipart，零新增依赖）。"""
    m = re.search(r'boundary="?([^";]+)"?', content_type or "")
    if not m:
        return []
    boundary = b"--" + m.group(1).encode("latin-1")
    parts = []
    for chunk in body.split(boundary):
        chunk = chunk.lstrip(b"\r\n")
        if not chunk or chunk.startswith(b"--") or b"\r\n\r\n" not in chunk:
            continue
        head, data = chunk.split(b"\r\n\r\n", 1)
        if data.endswith(b"\r\n"):
            data = data[:-2]
        field = filename = ""
        ctype = "application/octet-stream"
        for line in head.split(b"\r\n"):
            low = line.lower()
            if low.startswith(b"content-disposition:"):
                text = line.decode("utf-8", "replace")
                filename = _disp_param(text, "filename")
                if not filename:
                    # RFC 5987 形式：filename*=utf-8''xxx
                    m2 = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", text)
                    if m2:
                        filename = m2.group(1).strip()
                field = _disp_param(text, "name")
            elif low.startswith(b"content-type:"):
                ctype = line.decode("utf-8", "replace").split(":", 1)[1].strip()
        parts.append({
            "field": field, "filename": filename, "content_type": ctype, "data": data,
        })
    return parts


@app.post("/api/upload")
async def upload(request: Request):
    """接收附件：按日期落盘，文本类截取前 4000 字返回给前端/对话使用。"""
    content_type = request.headers.get("content-type", "")
    if not content_type.startswith("multipart/form-data"):
        raise HTTPException(status_code=400, detail="需要 multipart/form-data")
    body = await request.body()
    items = [p for p in _parse_multipart(body, content_type) if p["field"] == "files"]
    if not items:
        raise HTTPException(status_code=400, detail="缺少 files 字段")
    day_dir = _uploads_root() / datetime.now().strftime("%Y%m%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for item in items:
        raw = item["data"]
        filename = _decode_mime_word(item["filename"]) or "附件"
        if len(raw) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail=f"{filename} 超过 10MB")
        suffix = Path(filename).suffix.lower()[:10]
        file_id = uuid.uuid4().hex
        saved = day_dir / (file_id + suffix)
        saved.write_bytes(raw)
        is_image = item["content_type"].startswith("image/") or suffix in IMAGE_EXTS
        kind = "image" if is_image else "file"
        if is_image:
            # 配了视觉模型就转成文字，主模型才读得到；没配则留空走"未解析"分支
            mime = mimetypes.guess_type(filename)[0] or "image/jpeg"
            text = _describe_image(saved, mime)
        elif suffix in TEXT_EXTS:
            text = raw.decode("utf-8", errors="ignore")[:TEXT_LIMIT]
        else:
            text = ""
        rec = {
            "id": file_id,
            "name": filename,
            "size": len(raw),
            "kind": kind,
            "text": text,
        }
        (day_dir / (file_id + ".meta.json")).write_text(
            json.dumps(rec, ensure_ascii=False), encoding="utf-8"
        )
        records.append(rec)
    return {"files": records}


def _load_upload(file_id: str) -> dict | None:
    """按 id 读回上传记录（meta 与文件同目录），找不到或损坏返回 None。"""
    if not _ID_RE.match(file_id or ""):
        return None
    for meta in sorted(_uploads_root().glob(f"*/{file_id}.meta.json"), reverse=True):
        try:
            return json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("读取上传记录失败：%s", meta, exc_info=True)
            return None
    return None


def _compose_query(q: str, files: str) -> str:
    """把附件正文按 id 顺序前置到用户问题前；files 为空时原样返回。"""
    ids = [fid.strip() for fid in (files or "").split(",") if fid.strip()]
    if not ids:
        return q
    parts = []
    for fid in ids:
        rec = _load_upload(fid)
        if not rec:
            logger.warning("/chat/stream 未找到附件记录：%s", fid)
            continue
        name = rec.get("name") or fid
        text = rec.get("text") or ""
        if text:
            tag = "[图片内容（已由视觉模型识别）]" if rec.get("kind") == "image" else "[附件内容]"
            parts.append(f"{tag}\n文件名：{name}\n{text}")
        elif rec.get("kind") == "image":
            # 没有视觉模型时必须显式禁止猜测，否则主模型会按关键词自由发挥
            parts.append(
                f"[附件内容]\n文件名：{name}（图片）\n"
                "【重要约束】当前系统未开启图像识别，你完全看不到这张图片的任何内容。"
                "严禁猜测或编造图片里的菜品、文字、场景与数字。"
                "如果用户的问题指向这张图片，你的回复第一句必须是「（当前无法读取图片内容）」，"
                "然后只说明需要对方用文字描述，并且不得输出任何与图片相关的具体内容、菜单或步骤。"
            )
        else:
            parts.append(f"[附件内容]\n文件名：{name}（文件，暂未解析内容）")
    if not parts:
        return q
    return "\n\n".join(parts) + f"\n\n[用户问题]\n{q}"


_IMAGE_HINTS = ("这张图", "这图", "图片", "图里", "截图", "照片", "识别一下", "看看这", "这是什么")


def _has_unparsed_image(files: str) -> bool:
    """附件里是否存在"读了但没读出内容"的图片（即视觉模型未配置）。"""
    for fid in [f.strip() for f in (files or "").split(",") if f.strip()]:
        rec = _load_upload(fid)
        if rec and rec.get("kind") == "image" and not rec.get("text"):
            return True
    return False


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _unparsed_image_reply(session_id: str | None):
    """图片读不了时直接给出说明，避免主模型按关键词编造内容。"""
    answer = (
        "（当前无法读取图片内容）\n\n"
        "你上传的图片暂时识别不了：当前对话模型只支持文字输入，没有图像理解能力。\n\n"
        "两个办法：\n"
        "1. 用文字描述一下图片里是什么，我按文字来处理；\n"
        "2. 在项目 .env 里配置视觉模型（VISION_BASE_URL / VISION_API_KEY / VISION_MODEL），"
        "配置后图片会自动转成文字再交给我。\n\n"
        "如果这条消息里的其他文字问题需要先处理，把图片移除后重发一次即可。"
    )

    def gen():
        yield _sse("plan", {"tasks": [{"id": "t1", "scene": "doc"}]})
        yield _sse("task", {"task_id": "t1", "scene": "doc", "status": "success"})
        yield _sse("final", {
            "answer": answer,
            "intents": ["doc"],
            "session_id": session_id or uuid.uuid4().hex,
        })

    return StreamingResponse(gen(), media_type="text/event-stream")


def _image_seen_reply(recs: list[dict], session_id: str | None):
    """图片已识别时，直接把看到的内容交回，避免落入 doc/meal 节点后答非所问。"""
    parts = []
    for r in recs:
        parts.append(f"**{r.get('name') or '图片'}**\n{(r.get('text') or '').strip()}")
    answer = (
        "我看到了这些内容：\n\n" + "\n\n".join(parts) +
        "\n\n想围绕它继续问，直接说就行——比如「这道菜怎么做」「这个尾灯怎么换」「把这上面的文字整理成表」。"
    )

    def gen():
        yield _sse("plan", {"tasks": [{"id": "t1", "scene": "doc"}]})
        yield _sse("task", {"task_id": "t1", "scene": "doc", "status": "success"})
        yield _sse("final", {
            "answer": answer,
            "intents": ["doc"],
            "session_id": session_id or uuid.uuid4().hex,
        })

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/chat/stream")
async def chat_stream_with_files(q: str, session_id: str | None = None, files: str = ""):
    """带附件的对话流：先把附件正文拼进 query，再复用原事件流实现。

    注册在 chat 路由之前，同路径优先匹配；files 为空时与原接口完全一致。
    """
    if files:
        logger.info("/chat/stream 附件 files=%s", files)
        recs = [r for r in (_load_upload(f.strip()) for f in files.split(",") if f.strip()) if r]
        imgs = [r for r in recs if r.get("kind") == "image"]
        asks_about_image = any(h in (q or "") for h in _IMAGE_HINTS)
        if imgs and asks_about_image:
            seen = [r for r in imgs if (r.get("text") or "").strip()]
            if len(seen) == len(imgs):
                # 已识别：直接回传看到的内容，避免落入 doc/meal 后答非所问
                logger.info("图片已识别，直接回传识别结果")
                return _image_seen_reply(imgs, session_id)
            # 未识别：明确说明，不让主模型按关键词编造
            logger.warning("图片未解析且问题指向图片，走降级回复")
            return _unparsed_image_reply(session_id)
    return await chat_stream(q=_compose_query(q, files), session_id=session_id)


@app.get("/api/kb/recipes")
def kb_recipes():
    """菜谱列表：只返回列表页需要的精简字段。"""
    return {"items": [
        {
            "id": item.get("id"),
            "name": item.get("name"),
            "thumb": item.get("thumb"),
            "time_min": item.get("time_min"),
            "difficulty": item.get("difficulty"),
            "tags": item.get("tags") or [],
        }
        for item in _kb("recipes")["items"]
    ]}


@app.get("/api/kb/recipes/{recipe_id}")
def kb_recipe(recipe_id: str):
    """单个菜谱完整对象；找不到返回 404。"""
    for item in _kb("recipes")["items"]:
        if item.get("id") == recipe_id:
            return item
    raise HTTPException(status_code=404, detail=f"未找到菜谱：{recipe_id}")


@app.get("/api/kb/appliances")
def kb_appliances():
    """家电列表：只返回列表页需要的精简字段。"""
    return {"items": [
        {
            "id": item.get("id"),
            "name": item.get("name"),
            "thumb": item.get("thumb"),
            "symptoms_count": len(item.get("symptoms") or []),
        }
        for item in _kb("appliances")["items"]
    ]}


@app.get("/api/kb/appliances/{appliance_id}")
def kb_appliance(appliance_id: str):
    """单个家电完整对象；找不到返回 404。"""
    for item in _kb("appliances")["items"]:
        if item.get("id") == appliance_id:
            return item
    raise HTTPException(status_code=404, detail=f"未找到家电：{appliance_id}")


app.include_router(chat_router, prefix="/api")
app.include_router(memory_router, prefix="/api")
app.mount("/static", StaticFiles(directory=str(settings.frontend_dir)), name="static")


@app.get("/")
def index():
    return FileResponse(settings.frontend_dir / "index.html")


@app.get("/health")
def health():
    # 顺带暴露视觉模型是否加载成功，避免"改了 .env 但进程没读到"这类问题反复排查
    return {
        "ok": True,
        "model": settings.llm_model,
        "vision_configured": bool(
            settings.vision_api_key and settings.vision_base_url and settings.vision_model
        ),
        "vision_model": settings.vision_model,
        "vision_base_url": settings.vision_base_url,
        "vision_key_len": len(settings.vision_api_key or ""),
    }
