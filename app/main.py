"""启动入口：uvicorn app.main:app --reload"""
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.chat import router as chat_router
from app.api.memory import router as memory_router
from app.config import settings

app = FastAPI(title="居序Agent", description="日常生活多事务统筹 Agent")
app.include_router(chat_router, prefix="/api")
app.include_router(memory_router, prefix="/api")
app.mount("/static", StaticFiles(directory=str(settings.frontend_dir)), name="static")


@app.get("/")
def index():
    return FileResponse(settings.frontend_dir / "index.html")


@app.get("/health")
def health():
    return {"ok": True, "model": settings.llm_model}
