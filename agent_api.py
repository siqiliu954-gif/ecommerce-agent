"""Local API: python -m uvicorn agent_api:app --host 127.0.0.1 --port 8000 --workers 1"""
import asyncio
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
from web_agent_service import AgentService


class ChatRequest(BaseModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    question: str = Field(min_length=1, max_length=4000)
    enable_web: bool = False


def create_app(service=None):
    @asynccontextmanager
    async def lifespan(app):
        load_dotenv(ROOT / ".env", override=True)
        config = {name: os.getenv(name, "").strip() for name in
                  ["DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL", "TAVILY_API_KEY"]}
        app.state.service = service or AgentService(ROOT, config)
        app.state.lock = asyncio.Lock()
        yield
    app = FastAPI(title="电商分析 Agent API", version="1.0", lifespan=lifespan)

    @app.get("/health")
    async def health():
        config = app.state.service.config
        return {"ok": True, "model_configured": all(config.get(k) for k in
                ["DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"]),
                "web_configured": bool(config.get("TAVILY_API_KEY"))}

    @asynccontextmanager
    async def exclusive():
        try:
            await asyncio.wait_for(app.state.lock.acquire(), timeout=0.2)
        except TimeoutError:
            raise HTTPException(409, "已有任务正在处理，请等本轮结束后再操作")
        try:
            yield
        finally:
            app.state.lock.release()

    @app.post("/chat")
    async def chat(body: ChatRequest):
        config = app.state.service.config
        if not all(config.get(k) for k in ["DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"]):
            raise HTTPException(503, "DeepSeek 配置不完整，请检查本机 .env")
        async with exclusive():
            try:
                return await app.state.service.execute(body.session_id, body.request_id, body.question, body.enable_web)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            except Exception:
                raise HTTPException(503, "处理或保存失败，请检查后端终端与本地文件权限")

    @app.get("/sessions/{session_id}")
    async def history(session_id: str):
        try:
            return app.state.service.history(session_id)
        except ValueError:
            raise HTTPException(400, "会话编号或文件格式不正确")
        except OSError:
            raise HTTPException(503, "会话读取失败")

    @app.delete("/sessions/{session_id}")
    async def clear(session_id: str):
        async with exclusive():
            try:
                return app.state.service.clear(session_id)
            except ValueError:
                raise HTTPException(400, "会话编号或文件格式不正确")
            except OSError:
                raise HTTPException(503, "会话清除失败")
    return app


app = create_app()
