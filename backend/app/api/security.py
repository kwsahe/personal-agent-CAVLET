"""이 PC 의 화면에서 온 요청만 받는다. 다른 웹사이트가 localhost 를 노리는 공격을 막는다."""

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_config

# Next.js 정적 화면은 인라인 스크립트를 쓴다. 외부 주소는 하나도 허용하지 않는다.
CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline';"
    " img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none';"
    " base-uri 'none'; form-action 'none'; object-src 'none'"
)
HEADERS = {
    "content-security-policy": CSP,
    "cross-origin-resource-policy": "same-origin",
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
}


def error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status)


class LocalOnly:
    """Host 검사(DNS rebinding)와 Origin 검사(CSRF). 응답에는 보안 헤더를 붙인다."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            if scope["type"] == "lifespan":
                await self.app(scope, receive, send)
            return
        port = get_config().app_port
        hosts = {f"{h}:{port}" for h in ("127.0.0.1", "localhost", "[::1]")}
        headers = Headers(scope=scope)
        problem = None
        if headers.get("host", "").lower() not in hosts:
            problem = "이 PC에서만 접속할 수 있습니다."
        elif scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            origin = headers.get("origin")
            if (origin and origin.removeprefix("http://") not in hosts) or (
                headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none")
            ):
                problem = "다른 사이트에서 보낸 요청은 받지 않습니다."

        async def secured(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(HEADERS)
            await send(message)

        if problem:
            await error("FORBIDDEN", problem, 403)(scope, receive, secured)
        else:
            await self.app(scope, receive, secured)
