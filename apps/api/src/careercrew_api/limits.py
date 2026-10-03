"""Rejects oversized request bodies before they are read into memory."""

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class BodySizeLimit:
    """ASGI middleware: 413 when the declared body is too big, 411 when its size is not declared."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            rejection = self._reject(Headers(scope=scope))
            if rejection is not None:
                await rejection(scope, receive, send)
                return
        await self._app(scope, receive, send)

    def _reject(self, headers: Headers) -> JSONResponse | None:
        if "transfer-encoding" in headers:
            return JSONResponse({"detail": "Content-Length is required."}, status_code=411)
        length = headers.get("content-length", "0")
        if not length.isdecimal() or int(length) > self._max_bytes:
            return JSONResponse(
                {"detail": f"Request body is larger than {self._max_bytes} bytes."},
                status_code=413,
            )
        return None
