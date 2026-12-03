"""FastAPI entry point: REST API under /api/v1, web dashboard pages, Telegram bot lifecycle."""
import asyncio
import sys
from contextlib import asynccontextmanager, suppress
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from server.core.config import settings
from server.db.init_db import init_database
from server.routers import auth, edge, lockers, orders, ota, telegram
from server.services.ota_service import get_current_app_version
from server.services.telegram.bot import start_telegram_polling_safe

WEB_DIR = REPO_ROOT / "web"
PAGES = {
    "/": "index.html",
    "/login": "login.html",
    "/portal": "portal.html",
    "/lockers": "lockers.html",
    "/orders": "orders.html",
    "/users": "users.html",
    "/logs": "logs.html",
    "/ota": "ota.html",
    "/simulator": "simulator.html",
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_database()
    stop_event = asyncio.Event()
    bot_task = None
    if settings.TELEGRAM_BOT_TOKEN and settings.ENABLE_TELEGRAM_BOT_POLLING:
        bot_task = asyncio.create_task(start_telegram_polling_safe(stop_event))
    yield
    if bot_task:
        stop_event.set()
        with suppress(Exception):
            await asyncio.wait_for(bot_task, timeout=4.0)


app = FastAPI(title=settings.PROJECT_NAME, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
)

for module in (auth, orders, edge, lockers, telegram, ota):
    app.include_router(module.router, prefix=settings.API_V1_STR)


@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "ok",
        "app": settings.PROJECT_NAME,
        "env": settings.APP_ENV,
        "version": get_current_app_version(),
    }


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


def _page_route(filename: str):
    def serve():
        return FileResponse(WEB_DIR / filename)
    return serve


for path, filename in PAGES.items():
    app.add_api_route(path, _page_route(filename), methods=["GET"], include_in_schema=False)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server.main:app", host="0.0.0.0", port=8000, reload=True)
