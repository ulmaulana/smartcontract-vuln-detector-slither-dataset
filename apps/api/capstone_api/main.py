from datetime import timedelta
import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import httpx
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from . import analyses, auth, evaluation
from .config import settings
from .db import session
from .errors import error
from .model import bundle_info
from .models import KnowledgeSource, WorkerState, now
from .rag import read_corpus

log = logging.getLogger("capstone.api")


def payload_error(request: Request, code: str, message: str, status: int,
                  detail: list | None = None, headers: dict | None = None) -> JSONResponse:
    data = {"code": code, "message": message,
            "request_id": getattr(request.state, "request_id", None) or uuid4().hex}
    if detail:
        data["details"] = detail
    return JSONResponse(data, status_code=status, headers=headers)


def body_limit(path: str) -> int:
    return 20 * 1024 * 1024 if path == "/v1/evaluations/import" else 7 * 1024 * 1024


def body_too_large() -> HTTPException:
    return error(413, "body_too_large", "Ukuran permintaan melebihi batas")


class BodyLimit:
    """Count the bytes received; chunked requests carry no Content-Length to check."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = body_limit(scope["path"])
        received = 0

        async def counted():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise body_too_large()
            return message

        await self.app(scope, counted, send)


def create_app() -> FastAPI:
    cfg = settings()
    app = FastAPI(
        title="Smart Contract Capstone", version="1.0.0",
        docs_url=None if cfg.app_env == "production" else "/docs",
        redoc_url=None, openapi_url=None if cfg.app_env == "production" else "/openapi.json",
    )

    app.add_middleware(BodyLimit)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = uuid4().hex
        try:
            length = int(request.headers.get("content-length", "0"))
        except ValueError:
            length = -1
        if length < 0:
            return payload_error(request, "invalid_request", "Ukuran permintaan tidak valid", 400)
        if length > body_limit(request.url.path):
            return await http_error(request, body_too_large())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        data = exc.detail if isinstance(exc.detail, dict) else {}
        return payload_error(request, data.get("code", "request_failed"),
                             data.get("message", "Permintaan tidak dapat diproses"),
                             exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        fields = [{"field": ".".join(str(part) for part in item["loc"]), "type": item["type"]}
                  for item in exc.errors()[:20]]
        # Pydantic's input and context can contain passwords or source text.
        message = "Periksa kembali isian permintaan"
        field_names = {entry["field"] for entry in fields}
        if "body.source_code" in field_names:
            message = "Kode Solidity harus berisi teks UTF-8 yang valid"
        elif "body.filename" in field_names:
            message = "Gunakan nama file berekstensi .sol"
        return payload_error(request, "invalid_input", message, 422, fields)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        log.error("Database request %s: %s", request.state.request_id, type(exc).__name__)
        return payload_error(request, "database_unavailable", "Database belum bisa dihubungi", 503)

    @app.get("/health/live", tags=["kesehatan"])
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["kesehatan"], dependencies=[Depends(auth.check_service)])
    def ready():
        model = False
        worker = False
        database = False
        corpus = False
        chroma = False
        try:
            info = bundle_info()
            model = True
        except (OSError, ValueError, KeyError):
            info = None
        try:
            with session() as db:
                db.execute(text("SELECT 1"))
                database = True
                if info:
                    worker = db.scalar(select(WorkerState.worker_id).where(
                        WorkerState.bundle_sha256 == info.sha256,
                        WorkerState.last_seen > now() - timedelta(seconds=max(5, cfg.job_heartbeat_seconds * 3)),
                    ).limit(1)) is not None
                sources, digest = read_corpus(cfg)
                corpus = bool(sources["sources"]) and db.scalar(select(KnowledgeSource.chunk_id).where(
                    KnowledgeSource.corpus_version == digest,
                ).limit(1)) is not None
        except (SQLAlchemyError, ValueError, OSError, KeyError):
            pass
        if cfg.deepseek_api_key:
            try:
                protocol = "https" if cfg.chroma_ssl else "http"
                status = httpx.get(f"{protocol}://{cfg.chroma_host}:{cfg.chroma_port}/api/v2/heartbeat",
                                   timeout=2, trust_env=False).status_code
                chroma = status == 200
            except httpx.HTTPError:
                pass
        core = database and model and worker
        return JSONResponse({
            "ready": core, "database": database, "model": model, "worker": worker,
            "rag": {"configured": bool(cfg.deepseek_api_key.strip()), "chroma": chroma,
                    "corpus_indexed": corpus},
        }, status_code=200 if core else 503)

    router = APIRouter(prefix="/v1", dependencies=[Depends(auth.check_service)])
    router.include_router(auth.router)
    router.include_router(analyses.router)
    router.include_router(evaluation.router)

    @router.get("/models/current", tags=["model"])
    def metadata():
        try:
            return {**bundle_info().public(), "max_source_bytes": cfg.max_source_bytes,
                    "rag_enabled": bool(cfg.deepseek_api_key.strip())}
        except (OSError, ValueError, KeyError) as exc:
            raise error(503, "model_unavailable", "Bundle model belum tersedia") from exc

    app.include_router(router)
    return app


app = create_app()
