"""记忆查看 / 管理接口：查看画像、清空、手动加一条 fact（演示用）。"""
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.memory import db

logger = logging.getLogger("juxu.memory")
router = APIRouter()


class FactIn(BaseModel):
    subject: str
    attr: str
    value: str
    confidence: float = 0.9
    active: bool = True


@router.get("/memory")
async def get_memory():
    try:
        db.init_db()
        profile = {k: v for k, v, _ in db.load_profile(limit=8)}
        facts = db.list_active_facts()
        return {
            "profile": profile,
            "facts": facts,
            "episodes_count": db.count_episodes(),
        }
    except Exception as e:  # noqa: BLE001
        logger.warning("[memory] GET /memory failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/memory/clear")
async def clear_memory():
    try:
        db.clear_all()
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        logger.warning("[memory] POST /memory/clear failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/memory/fact")
async def add_fact(fact: FactIn):
    try:
        db.upsert_fact(
            subject=fact.subject.strip(),
            attr=fact.attr.strip(),
            value=fact.value.strip(),
            confidence=float(fact.confidence),
            active=fact.active,
        )
        return {"ok": True, "fact": fact.model_dump()}
    except Exception as e:  # noqa: BLE001
        logger.warning("[memory] POST /memory/fact failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
