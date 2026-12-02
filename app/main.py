"""Goal Board: a personal goal tracker with AI agents, backed by SQLite."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import AUTO_INIT_DB, MODEL, WEB_DIR
from .agents.client import ai_enabled
from .db import backend_name, init_db
from .routers import agents, auth, board, mindmaps

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("goalboard")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if AUTO_INIT_DB:
        init_db()
    logger.info("Storage backend: %s", backend_name())
    if ai_enabled():
        logger.info("AI agents enabled on model %s", MODEL)
    else:
        logger.info("ANTHROPIC_API_KEY not set - agents will use the offline planner")
    yield


app = FastAPI(
    title="Goal Board",
    description="Goals, milestones, and steps, with AI agents that help plan and review them.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(board.router)
app.include_router(agents.router)
app.include_router(mindmaps.router)


@app.get("/api/health", tags=["meta"])
def health() -> dict:
    return {
        "status": "ok",
        "ai_enabled": ai_enabled(),
        "model": MODEL,
        "storage": backend_name(),
    }


# The UI is plain static files, served from the same origin as the API.
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")
