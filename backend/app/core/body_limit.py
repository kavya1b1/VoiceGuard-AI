"""ASGI request-body size limiting enforced while the body is being RECEIVED.

Starlette parses multipart bodies before a route handler runs, so a size check inside the
handler happens only after the whole upload has been read. This middleware closes that gap:
  * a declared Content-Length above the limit is rejected immediately (HTTP 413) with the body
    never read;
  * for chunked / undeclared bodies, bytes are counted as they arrive and the request is
    aborted the moment the limit is crossed.
Per-path limits let the audio endpoint accept large files while every other endpoint stays small.
"""

from collections.abc import Awaitable, Callable, MutableMapping
import json
from typing import Any

from fastapi import HTTPException

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


class RequestBodyTooLarge(HTTPException):
    """Raised from `receive` when a streamed body crosses the configured limit.

    Subclasses HTTPException (413) deliberately: FastAPI's body parsing converts any *other*
    exception raised while reading the body into a generic HTTP 400.
    """

    def __init__(self, limit: int) -> None:
        super().__init__(status_code=413, detail=f"Request body exceeds the {limit}-byte limit.")
        self.limit = limit


async def _send_413(send: Send, limit: int) -> None:
    body = json.dumps({"detail": f"Request body too large (limit {limit} bytes)."}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class RequestBodyLimitMiddleware:
    def __init__(
        self,
        app: Callable[[Scope, Receive, Send], Awaitable[None]],
        default_limit: Callable[[], int],
        path_limits: Callable[[], dict[str, int]],
    ) -> None:
        self.app = app
        self._default_limit = default_limit
        self._path_limits = path_limits

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        limit = self._path_limits().get(scope.get("path", ""), self._default_limit())

        declared: int | None = None
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = None
                break
        if declared is not None and declared > limit:
            await _send_413(send, limit)
            return

        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise RequestBodyTooLarge(limit)
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except RequestBodyTooLarge:
            # Normally converted to 413 by the registered exception handler; this is the
            # fallback if it surfaces past the app before any response was started.
            if not started:
                await _send_413(send, limit)
