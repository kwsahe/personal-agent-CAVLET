"""`python -m app.main` — 화면과 API 를 이 PC 에서만 열고, 일꾼을 따로 띄워 돌본다."""

import asyncio
import contextlib
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import security, system, work
from app.core.config import ROOT, get_config
from app.db.migrate import upgrade
from app.db.session import put_setting, write

log = logging.getLogger("server")
WEB = ROOT / "apps" / "web" / "out"


async def keep_worker() -> None:
    """일꾼이 죽으면 다시 띄운다. 이 서버가 꺼지면 표준 입력이 닫혀 일꾼도 스스로 멈춘다."""
    fails = 0
    while True:
        p = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "app.worker", "--attached", stdin=asyncio.subprocess.PIPE, cwd=str(ROOT / "backend")
        )
        started = asyncio.get_running_loop().time()
        try:
            await p.wait()
        except asyncio.CancelledError:
            assert p.stdin
            p.stdin.close()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(p.wait(), 15)
            if p.returncode is None:
                p.kill()
            raise
        fails = 0 if asyncio.get_running_loop().time() - started > 60 else fails + 1
        delay = min(2**fails, 30)
        log.error("일꾼이 멈춰 %d초 뒤 다시 시작합니다(종료 코드 %s).", delay, p.returncode)
        await asyncio.sleep(delay)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    upgrade()
    with write() as s:
        put_setting(s, "login_session", None)  # 지난 실행에서 남은 표시
        put_setting(s, "windows_control", None)  # 이 PC 를 다루는 기능은 켤 때마다 사용자가 다시 허락한다
    keeper = asyncio.create_task(keep_worker()) if app.state.with_worker else None
    yield
    if keeper:
        keeper.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await keeper


def create_app(*, with_worker: bool = True) -> FastAPI:
    app = FastAPI(
        title="Personal Agent",
        version="0.2.0",
        description=(
            "이 PC 안에서만 열리는 개인 비서 API. 시각은 UTC ISO 8601, 금액은 정수 micro-USD(1달러 = 1,000,000), "
            '번호는 UUID. 오류는 `{"error": {"code", "message"}}` 모양입니다. '
            "`POST /api/chat`과 `POST /api/tasks`는 `Idempotency-Key` 헤더로 중복 요청을 막을 수 있습니다."
        ),
        lifespan=lifespan,
        docs_url=None,  # 외부 CDN 을 쓰는 문서 화면은 열지 않는다. 명세는 /openapi.json
        redoc_url=None,
    )
    app.state.with_worker = with_worker
    app.add_middleware(security.LocalOnly)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException) -> JSONResponse:
        d = e.detail if isinstance(e.detail, dict) else {"code": f"HTTP_{e.status_code}", "message": str(e.detail)}
        return security.error(d["code"], d["message"], e.status_code)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        where = ", ".join(sorted({str(x["loc"][-1]) for x in e.errors()}))
        return security.error("BAD_INPUT", f"입력을 확인해 주세요: {where}", 422)

    @app.exception_handler(Exception)
    async def _crash(_: Request, e: Exception) -> JSONResponse:
        log.error("처리하지 못한 오류: %s", type(e).__name__)
        return security.error("INTERNAL", "프로그램 오류가 났습니다. 다시 시도해 주세요.", 500)

    app.include_router(work.router, tags=["대화와 작업"])
    app.include_router(system.router, tags=["기억·비용·설정"])
    app.include_router(system.health_router, tags=["상태"])
    if WEB.exists():
        app.mount("/", StaticFiles(directory=WEB, html=True))
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s 서버 %(levelname)s %(message)s")
    cfg = get_config()
    log.info("http://%s:%d 에서 열립니다. 끝내려면 Ctrl+C 를 누르세요.", cfg.app_bind_host, cfg.app_port)
    uvicorn.run(
        create_app(), host=cfg.app_bind_host, port=cfg.app_port, log_level="warning", timeout_graceful_shutdown=3
    )


if __name__ == "__main__":
    main()
