"""全局兜底：agent.invoke 抛异常时，/api/chat 与 /api/chat/debug 必须返回 200 +
兜底话术，绝不能把异常抛给 FastAPI（不能出现 500）。"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.chat import router

_FALLBACK = "这次没能处理成功，可以换个说法再试一次。"


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_chat_200_fallback_when_agent_raises(monkeypatch, client):
    async def _boom(*a, **k):
        raise RuntimeError("agent down")

    monkeypatch.setattr("app.api.chat.agent.ainvoke", _boom)

    resp = client.post("/chat", json={"query": "今晚吃什么"})
    assert resp.status_code == 200                      # 不能 500
    body = resp.json()
    assert body["answer"] == _FALLBACK
    assert body["intents"] == []
    assert body["slots"] == {}
    assert body["blocks"] == []


def test_chat_debug_200_fallback_when_agent_raises(monkeypatch, client):
    async def _boom(*a, **k):
        raise RuntimeError("agent down")

    monkeypatch.setattr("app.api.chat.agent.ainvoke", _boom)

    resp = client.post("/chat/debug", json={"query": "今晚吃什么"})
    assert resp.status_code == 200                      # 不能 500
    assert resp.json()["answer"] == _FALLBACK
