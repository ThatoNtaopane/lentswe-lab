"""Lentswe Lab — FastAPI Application Entrypoint."""

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import init_db
from app.routers import auth, cache, glossaries, jobs, localiser, projects

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    settings.master_glossary_path.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(
    title="Lentswe Lab API",
    description=(
        "AI Pre-Translation, Multi-Glossary Management (with Master Glossary Folder & Conflict Flagging), "
        "and Dual-Locale Sesotho Orthography Localisation Platform (st-ZA PanSALB & st-LS PEMS 1833)."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(glossaries.router)
app.include_router(projects.router)
app.include_router(jobs.router)
app.include_router(localiser.router)
app.include_router(cache.router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/api/health", tags=["System"])
def health_check():
    return {
        "status": "ok",
        "app": settings.app_name,
        "gemini_configured": bool(settings.gemini_api_key.strip()),
        "gemini_model": settings.gemini_model,
    }


@app.get("/", include_in_schema=False)
def serve_dashboard():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"message": "Lentswe Lab API is running. Visit /docs for interactive API documentation."}
