import json
from collections.abc import Callable
from typing import Any

from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mocks.common.state import MockState, RequestLogEntry

ReferenceExtractor = Callable[[str, Any], str | None]


class RequestLogMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        state: MockState,
        reference_extractor: ReferenceExtractor,
        exclude_paths: frozenset[str] = frozenset(),
    ) -> None:
        self.app = app
        self.state = state
        self.reference_extractor = reference_extractor
        self.exclude_paths = exclude_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        if (
            path == "/health"
            or path.startswith("/_control")
            or path in self.exclude_paths
        ):
            await self.app(scope, receive, send)
            return

        body_chunks: list[bytes] = []
        disconnect_message: Message | None = None
        while True:
            try:
                message = await receive()
            except OSError:
                disconnect_message = {"type": "http.disconnect"}
                break

            if message["type"] == "http.disconnect":
                disconnect_message = message
                break
            if message["type"] != "http.request":
                continue

            body_chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break

        raw_body = b"".join(body_chunks)
        body = self._parse_body(raw_body)
        entry = RequestLogEntry(
            received_at=self.state.clock(),
            method=scope["method"],
            path=path,
            body=body,
            reference=self.reference_extractor(path, body),
            response_status=None,
        )
        self.state.request_log.append(entry)

        replayed_body = False
        delivered_disconnect = False
        disconnected = disconnect_message is not None

        async def replay_receive() -> Message:
            nonlocal replayed_body, delivered_disconnect
            if not replayed_body:
                replayed_body = True
                return {
                    "type": "http.request",
                    "body": raw_body,
                    "more_body": False,
                }
            if disconnect_message is not None and not delivered_disconnect:
                delivered_disconnect = True
                return disconnect_message
            try:
                return await receive()
            except OSError:
                return {"type": "http.disconnect"}

        async def logged_send(message: Message) -> None:
            nonlocal disconnected
            if message["type"] == "http.response.start":
                request_state = scope.get("state", {})
                if not request_state.get("no_answer", False):
                    entry.response_status = message["status"]
            if disconnected:
                return
            try:
                await send(message)
            except OSError:
                disconnected = True

        try:
            await self.app(scope, replay_receive, logged_send)
        except ClientDisconnect:
            return

    @staticmethod
    def _parse_body(raw_body: bytes) -> Any:
        if not raw_body:
            return None
        text = raw_body.decode("utf-8", errors="replace")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
