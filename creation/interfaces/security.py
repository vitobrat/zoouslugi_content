"""Loopback-host, same-origin POST, and bounded-upload protection."""

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from creation.domain.value_objects import MAX_INPUT_BYTES

UPLOAD_ROUTE = "/api/v1/requests/with-files"
MAX_MULTIPART_BYTES = MAX_INPUT_BYTES + 512 * 1024
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
        "object-src 'none'; base-uri 'none'; form-action 'self'"
    ),
}


class LocalUISecurityMiddleware:
    """Restrict mutations to the trusted local UI, without enabling CORS."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Check request metadata and attach headers to success and error replies."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def secured_send(message: Message) -> None:
            """Set security headers before ASGI starts any HTTP response."""
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers[name] = value
            await send(message)

        headers = Headers(scope=scope)
        if scope["method"] in {"POST", "PATCH", "DELETE", "PUT"}:
            host = headers.get("host")
            scheme = scope["scheme"]
            if (
                headers.get("origin") != f"{scheme}://{host}"
                or headers.get("x-pi-ui") != "1"
            ):
                await JSONResponse(
                    {"detail": "Запрос должен исходить из интерфейса Pi."}, status_code=403,
                )(scope, receive, secured_send)
                return
            path = scope["path"].rstrip("/")
            if path == UPLOAD_ROUTE or (
                path == "/api/v1/generations" and "multipart/" in headers.get("content-type", "").lower()
            ):
                length = headers.get("content-length", "")
                if not length.isascii() or not length.isdecimal() or len(length) > 12:
                    await JSONResponse(
                        {"detail": "Нужен Content-Length."}, status_code=411,
                    )(scope, receive, secured_send)
                    return
                if int(length) > MAX_MULTIPART_BYTES:
                    await JSONResponse(
                        {"detail": "Суммарный размер вложений больше 32 МиБ."}, status_code=413,
                    )(scope, receive, secured_send)
                    return
        await self._app(scope, receive, secured_send)
