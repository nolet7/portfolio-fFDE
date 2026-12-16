"""HTTP API. Run with ``uvicorn --factory app.main:create_app``."""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import assistant
from app.auth import Actor, require
from app.config import Settings
from app.corpus import CorpusError, CorpusStore, TenantNotFound, View
from app.engine import Result, answer
from app.observability import configure_logging, log, request_id
from app.ratelimit import RateLimiter
from app.schema import Role

STATIC = Path(__file__).with_name("static")
API_VERSION = "1.0.0"
logger = logging.getLogger("northstar.api")
audit_logger = logging.getLogger("northstar.audit")

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


class Question(BaseModel):
    question: str = Field(min_length=4, max_length=500, pattern=r"\S")


class Citation(BaseModel):
    id: str
    doc_id: str
    source: str
    revision: int
    page: int
    printed_page: str | None
    fiscal_year: int
    text: str
    document_sha256: str


class AnswerPart(BaseModel):
    item: str
    status: Literal["answered", "unresolved"]
    answer: str | None
    reason: str | None
    citations: list[str]


class AskResponse(BaseModel):
    status: Literal["answered", "partial", "refused"]
    answer: str
    reason: str | None
    parts: list[AnswerPart]
    sources: list[Citation]
    model_suggestion: str | None = Field(
        default=None, description="Unverified AI-generated follow-up question; never part of the answer."
    )
    request_id: str


class DocumentOut(BaseModel):
    doc_id: str
    title: str
    fiscal_year: int
    revision: int
    filed_at: str
    classification: str


class DocumentsResponse(BaseModel):
    documents: list[DocumentOut]
    request_id: str


class ReloadResponse(BaseModel):
    status: Literal["reloaded"]
    documents: int
    facts: int
    request_id: str


class ErrorResponse(BaseModel):
    detail: str
    request_id: str


ERRORS: dict[int | str, dict[str, object]] = {code: {"model": ErrorResponse} for code in (401, 403, 413, 422, 429, 503)}


def to_response(result: Result, rid: str) -> AskResponse:
    citations = [
        Citation(
            id=f.fact_id,
            doc_id=d.doc_id,
            source=d.title,
            revision=d.revision,
            page=f.page,
            printed_page=f.printed_page,
            fiscal_year=f.fiscal_year,
            text=f.text,
            document_sha256=d.sha256,
        )
        for f, d in result.evidence
    ]
    parts = [
        AnswerPart(
            item=p.description,
            status=p.status,
            answer=p.answer,
            reason=p.reason,
            citations=[f.fact_id for f, _ in p.evidence],
        )
        for p in result.parts
    ]
    return AskResponse(
        status=result.status,
        answer=result.answer,
        reason=result.reason,
        parts=parts,
        sources=citations,
        request_id=rid,
    )


def create_app(settings: Settings | None = None, http_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.validate()
    configure_logging(settings.log_level, settings.audit_log_path)
    store = CorpusStore(settings.data_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        tenants = await run_in_threadpool(store.check_all)  # fail fast on invalid data
        log(logger, "startup", env=settings.env, auth_mode=settings.auth_mode, tenants=tenants, version=API_VERSION)
        async with httpx.AsyncClient(transport=http_transport, timeout=settings.ollama_timeout_seconds) as client:
            app.state.http = client
            yield

    app = FastAPI(
        title="Northstar Financial Report Analyzer",
        version=API_VERSION,
        lifespan=lifespan,
        docs_url="/docs" if settings.env != "prod" else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.store = store
    identity_limiter = RateLimiter(settings.rate_limit_per_minute)
    client_limiter = RateLimiter(settings.rate_limit_per_minute * 5)

    @app.middleware("http")
    async def edge(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        rid = request_id(request.headers.get("x-request-id"))
        request.state.request_id = rid
        started = time.perf_counter()
        response: Response
        length = request.headers.get("content-length")
        if length is None and "transfer-encoding" in request.headers:
            response = JSONResponse({"detail": "Content-Length required", "request_id": rid}, 411)
        elif length is not None and (not length.isdigit() or int(length) > settings.max_body_bytes):
            response = JSONResponse({"detail": "Request body too large", "request_id": rid}, 413)
        elif request.url.path.startswith("/v1/") and (
            retry := client_limiter.check(request.client.host if request.client else "unknown")
        ):
            response = JSONResponse(
                {"detail": "Too many requests", "request_id": rid}, 429, headers={"Retry-After": str(retry)}
            )
        else:
            try:
                response = await call_next(request)
            except Exception:
                logger.exception("unhandled_error", extra={"fields": {"request_id": rid}})
                response = JSONResponse({"detail": "Internal error", "request_id": rid}, 500)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = CSP
        if settings.env == "prod":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
        log(
            logger,
            "http_request",
            request_id=rid,
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            {"detail": exc.detail, "request_id": request.state.request_id},
            exc.status_code,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Do not echo submitted input back; it may contain sensitive text.
        fields = sorted({".".join(str(p) for p in err.get("loc", ())[1:]) or "body" for err in exc.errors()})
        return JSONResponse(
            {"detail": f"Invalid request: {', '.join(fields)}", "request_id": request.state.request_id}, 422
        )

    def limited(actor: Actor) -> None:
        retry = identity_limiter.check(f"{actor.tenant}:{actor.subject}")
        if retry:
            raise HTTPException(429, "Too many requests", headers={"Retry-After": str(retry)})

    def any_role(actor: Actor = Depends(require(Role.ANALYST, Role.CONTROLLER))) -> Actor:
        limited(actor)
        return actor

    def controller(actor: Actor = Depends(require(Role.CONTROLLER))) -> Actor:
        limited(actor)
        return actor

    async def view_for(actor: Actor) -> View | None:
        try:
            corpus = await run_in_threadpool(store.get, actor.tenant)
        except TenantNotFound:
            return None
        except CorpusError as exc:
            log(logger, "corpus_unavailable", severity=logging.ERROR, tenant=actor.tenant, error=str(exc)[:500])
            raise HTTPException(503, "Report corpus unavailable") from exc
        return View.for_role(corpus, actor.role)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/livez", tags=["operations"])
    def livez() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/readyz", tags=["operations"], responses={503: {"model": ErrorResponse}})
    async def readyz(request: Request) -> JSONResponse:
        try:
            await run_in_threadpool(store.check_all)
        except CorpusError as exc:
            log(logger, "readiness_failed", severity=logging.ERROR, error=str(exc)[:500])
            return JSONResponse({"detail": "unavailable", "request_id": request.state.request_id}, 503)
        return JSONResponse({"status": "ready"})

    @app.get("/v1/config", tags=["meta"])
    def client_config() -> dict[str, str]:
        return {"auth_mode": settings.auth_mode, "version": API_VERSION}

    @app.post("/v1/ask", response_model=AskResponse, responses=ERRORS, tags=["analysis"])
    async def ask(body: Question, request: Request, actor: Actor = Depends(any_role)) -> AskResponse:
        rid: str = request.state.request_id
        view = await view_for(actor)
        if view is None:
            result = Result("refused", "No reports are available for your organization.", "no_reports", [], [])
        else:
            result = answer(body.question, view)
        response = to_response(result, rid)
        if result.status != "refused":
            response.model_suggestion = await assistant.suggest(
                settings, request.app.state.http, [f.text for f, _ in result.evidence], rid
            )
        audit: dict[str, object] = {
            "request_id": rid,
            "subject": actor.subject,
            "tenant": actor.tenant,
            "role": actor.role.value,
            "question_sha256": hashlib.sha256(body.question.encode()).hexdigest(),
            "outcome": result.status,
            "reason": result.reason,
            "fact_ids": [f.fact_id for f, _ in result.evidence],
            "doc_ids": sorted({d.doc_id for _, d in result.evidence}),
        }
        if settings.audit_include_question:
            audit["question"] = body.question
        audit_logger.info("financial_query", extra={"fields": audit})
        log(
            logger,
            "financial_query",
            request_id=rid,
            outcome=result.status,
            reason=result.reason,
            citations=len(response.sources),
        )
        return response

    @app.get("/v1/documents", response_model=DocumentsResponse, responses=ERRORS, tags=["analysis"])
    async def documents(request: Request, actor: Actor = Depends(any_role)) -> DocumentsResponse:
        view = await view_for(actor)
        docs = sorted((view.documents.values() if view else []), key=lambda d: (d.fiscal_year, d.filed_at))
        return DocumentsResponse(
            documents=[
                DocumentOut(
                    doc_id=d.doc_id,
                    title=d.title,
                    fiscal_year=d.fiscal_year,
                    revision=d.revision,
                    filed_at=d.filed_at.isoformat(),
                    classification=d.classification,
                )
                for d in docs
            ],
            request_id=request.state.request_id,
        )

    @app.post("/v1/admin/reload", response_model=ReloadResponse, responses=ERRORS, tags=["administration"])
    async def reload(request: Request, actor: Actor = Depends(controller)) -> ReloadResponse:
        store.invalidate(actor.tenant)
        try:
            corpus = await run_in_threadpool(store.get, actor.tenant)
        except (TenantNotFound, CorpusError) as exc:
            log(audit_logger, "corpus_reload_failed", request_id=request.state.request_id, subject=actor.subject)
            raise HTTPException(503, "Report corpus unavailable") from exc
        log(
            audit_logger,
            "corpus_reloaded",
            request_id=request.state.request_id,
            subject=actor.subject,
            tenant=actor.tenant,
            documents=len(corpus.documents),
        )
        return ReloadResponse(
            status="reloaded",
            documents=len(corpus.documents),
            facts=len(corpus.facts),
            request_id=request.state.request_id,
        )

    return app
