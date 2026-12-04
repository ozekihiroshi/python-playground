from __future__ import annotations

from dataclasses import asdict
import io
import os
from pathlib import Path
import secrets
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.lessons import build_ipynb_bytes, load_catalog, validate_cells
from app.lti import LtiManager, SESSION_COOKIE, SessionUser
from app.sandbox import PythonSandboxRunner, RateLimiter
from app.storage import PlaygroundStorage

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Python Playground", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

LESSON_METAS, LESSON_CELLS = load_catalog()
LESSON_BY_ID = {m.id: m for m in LESSON_METAS}

storage = PlaygroundStorage(os.environ.get("DB_PATH", "/data/playground.sqlite"))
runner = PythonSandboxRunner()
rate_limiter = RateLimiter()
lti = LtiManager()

DEMO_ENABLED = os.environ.get("DEMO_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
DEMO_RPM = int(os.environ.get("DEMO_RUNS_PER_MINUTE", "15"))
AUTH_RPM = int(os.environ.get("AUTH_RUNS_PER_MINUTE", "30"))


class CellPayload(BaseModel):
    id: str = Field(default="cell-1", max_length=64)
    type: str = Field(default="code", pattern="^(markdown|code)$")
    source: str = Field(default="")


class SaveNotebookRequest(BaseModel):
    cells: list[CellPayload]


class RunNotebookRequest(BaseModel):
    lesson_id: str = Field(default="ja/scratchpad", max_length=160)
    cells: list[CellPayload]
    run_up_to: int | None = Field(default=None, ge=0, le=120)
    stdin: str = Field(default="", max_length=16384)


class DownloadRequest(BaseModel):
    lesson_id: str = Field(default="ja/scratchpad", max_length=160)
    cells: list[CellPayload]


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if xff:
        return xff
    return request.client.host if request.client else "unknown"


def _current_user(request: Request) -> SessionUser | None:
    return lti.decode_session(request.cookies.get(SESSION_COOKIE))


def _require_access(request: Request) -> SessionUser | None:
    user = _current_user(request)
    if user is None and not DEMO_ENABLED:
        raise HTTPException(status_code=403, detail="Moodle からのログインが必要です。")
    return user


def _resolve_lesson_id(raw: str, lang_hint: str = "") -> str:
    req = raw.strip().lstrip("/")
    if req in LESSON_BY_ID:
        return req
    if lang_hint in ("ja", "en") and f"{lang_hint}/{req}" in LESSON_BY_ID:
        return f"{lang_hint}/{req}"
    for prefix in ("ja", "en"):
        if f"{prefix}/{req}" in LESSON_BY_ID:
            return f"{prefix}/{req}"
    default_lang = "en" if lang_hint == "en" else "ja"
    return f"{default_lang}/scratchpad" if f"{default_lang}/scratchpad" in LESSON_BY_ID else (
        LESSON_METAS[0].id if LESSON_METAS else "ja/scratchpad"
    )


@app.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


@app.get("/")
async def index(request: Request) -> Response:
    if not DEMO_ENABLED and _current_user(request) is None:
        return JSONResponse(
            {"detail": "Moodle のコース内リンクから起動してください。"},
            status_code=403,
        )
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/bootstrap")
async def bootstrap(request: Request) -> dict:
    user = _require_access(request)
    requested = request.query_params.get("lesson", "").strip()
    lang_hint = request.query_params.get("lang", "").strip().lower()
    initial = _resolve_lesson_id(requested, lang_hint)
    initial_lang = LESSON_BY_ID[initial].lang if initial in LESSON_BY_ID else "ja"
    return {
        "mode": "lti" if user else "demo",
        "demo_enabled": DEMO_ENABLED,
        "lti_enabled": lti.enabled,
        "user": {"name": user.name, "role": user.role} if user else None,
        "initial_lesson": initial,
        "initial_lang": initial_lang,
        "lessons": [asdict(m) for m in LESSON_METAS],
    }


@app.get("/api/lessons/{lesson_id:path}")
async def get_lesson(lesson_id: str, request: Request) -> dict:
    user = _require_access(request)
    if lesson_id not in LESSON_CELLS:
        raise HTTPException(status_code=404, detail="指定された単元が見つかりません。")
    initial_cells = LESSON_CELLS[lesson_id]
    saved = storage.get_lesson_cells(user.user_id, lesson_id) if user else None
    return {
        "meta": asdict(LESSON_BY_ID[lesson_id]),
        "cells": saved if saved is not None else initial_cells,
        "has_saved": saved is not None,
    }


@app.put("/api/lessons/{lesson_id:path}")
async def save_lesson(lesson_id: str, payload: SaveNotebookRequest, request: Request) -> dict:
    user = _require_access(request)
    if lesson_id not in LESSON_CELLS:
        raise HTTPException(status_code=404, detail="指定された単元が見つかりません。")
    try:
        cleaned = validate_cells([c.model_dump() for c in payload.cells])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if user:
        storage.save_lesson_cells(user.user_id, lesson_id, cleaned)
        return {"saved_to": "server"}
    return {"saved_to": "browser"}


@app.post("/api/lessons/{lesson_id:path}/reset")
async def reset_lesson(lesson_id: str, request: Request) -> dict:
    user = _require_access(request)
    if lesson_id not in LESSON_CELLS:
        raise HTTPException(status_code=404, detail="指定された単元が見つかりません。")
    if user:
        storage.reset_lesson_cells(user.user_id, lesson_id)
    return {
        "meta": asdict(LESSON_BY_ID[lesson_id]),
        "cells": LESSON_CELLS[lesson_id],
        "has_saved": False,
    }


@app.post("/api/run")
async def run_notebook(payload: RunNotebookRequest, request: Request) -> dict:
    user = _require_access(request)
    limiter_key = f"user:{user.user_id}" if user else f"ip:{_client_ip(request)}"
    limit = AUTH_RPM if user else DEMO_RPM
    if not rate_limiter.allow(limiter_key, limit):
        raise HTTPException(
            status_code=429,
            detail=f"実行回数の上限（1分間あたり{limit}回）に達しました。少し待ってから再実行してください。",
        )
    try:
        cleaned = validate_cells([c.model_dump() for c in payload.cells])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if user and payload.lesson_id in LESSON_CELLS:
        storage.save_lesson_cells(user.user_id, payload.lesson_id, cleaned)

    code_cells = [c for c in cleaned if c["type"] == "code"]
    if payload.run_up_to is not None:
        code_cells = code_cells[: payload.run_up_to + 1]

    return await runner.execute(cells=code_cells, stdin_text=payload.stdin)


@app.post("/api/download-ipynb")
async def download_ipynb(payload: DownloadRequest, request: Request) -> StreamingResponse:
    _require_access(request)
    try:
        cleaned = validate_cells([c.model_dump() for c in payload.cells])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raw = build_ipynb_bytes(cleaned)
    base = payload.lesson_id.split("/")[-1]
    if not base.endswith(".ipynb"):
        base += ".ipynb"
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in base)
    return StreamingResponse(
        io.BytesIO(raw),
        media_type="application/x-ipynb+json",
        headers={"Content-Disposition": f'attachment; filename="{safe}"'},
    )


@app.api_route("/lti13/login", methods=["GET", "POST"])
async def lti_login(request: Request) -> RedirectResponse:
    if not lti.enabled:
        raise HTTPException(status_code=503, detail="Moodle LTI 1.3 はまだ設定されていません。")
    params = dict(request.query_params)
    if request.method == "POST":
        form = await request.form()
        params.update({k: str(v) for k, v in form.items()})

    login_hint = params.get("login_hint", "").strip()
    if not login_hint:
        raise HTTPException(status_code=400, detail="login_hint がありません。")

    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    target_lesson = lti.extract_lesson_from_uri(params.get("target_link_uri", ""))
    storage.create_lti_state(state, nonce, target_lesson)

    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.url.netloc)
    redirect_uri = f"{scheme}://{host}/lti13/launch"
    url = lti.build_oidc_redirect(
        login_hint=login_hint,
        lti_message_hint=params.get("lti_message_hint", ""),
        redirect_uri=redirect_uri,
        state=state,
        nonce=nonce,
        client_id=params.get("client_id", ""),
    )
    return RedirectResponse(url=url, status_code=302)


@app.post("/lti13/launch")
async def lti_launch(request: Request) -> RedirectResponse:
    if not lti.enabled:
        raise HTTPException(status_code=503, detail="Moodle LTI 1.3 はまだ設定されていません。")
    form = await request.form()
    id_token = str(form.get("id_token", "")).strip()
    state = str(form.get("state", "")).strip()
    if not id_token or not state:
        raise HTTPException(status_code=400, detail="LTI 起動パラメータが不足しています。")

    saved = storage.consume_lti_state(state)
    if saved is None:
        raise HTTPException(status_code=400, detail="LTI セッションの有効期限が切れました。Moodle から再度開いてください。")
    expected_nonce, state_lesson = saved

    try:
        user, token_lesson = await lti.verify_id_token(id_token, expected_nonce)
    except Exception as exc:
        raise HTTPException(status_code=403, detail=f"LTI 認証に失敗しました: {exc}") from exc

    lesson = token_lesson or state_lesson
    target = f"/?lesson={quote(lesson)}" if lesson else "/"
    resp = RedirectResponse(url=target, status_code=303)
    resp.set_cookie(
        key=SESSION_COOKIE,
        value=lti.encode_session(user),
        httponly=True,
        secure=True,
        samesite="none",
        max_age=12 * 3600,
    )
    return resp
