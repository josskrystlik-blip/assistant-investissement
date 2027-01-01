"""Contrôles faits avant toute page : hôte, origine, format, taille. En-têtes de protection."""

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from trading_assistant.shared.logging import correlated

MAX_BODY = 65_536
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';"
        " form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": (
        "publickey-credentials-get=(self), publickey-credentials-create=(self),"
        " camera=(), microphone=(), geolocation=()"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


def _refusal(scope: Scope, origin: str) -> str | None:
    headers = Headers(scope=scope)
    if headers.getlist("host") != [origin.removeprefix("http://")]:
        return "hôte refusé"  # déjoue une page web qui ferait pointer son nom vers cette machine
    if scope["method"] in {"GET", "HEAD"}:
        return None
    if scope["method"] != "POST" or headers.getlist("origin") != [origin]:
        return "origine refusée"
    if headers.get("content-type") != "application/json":
        return "format refusé"
    length = headers.get("content-length", "")
    if not (length.isascii() and length.isdigit()) or int(length) > MAX_BODY:
        return "taille refusée"
    return None


class Guard:
    def __init__(self, app: ASGIApp, origin: str) -> None:
        self._app = app
        self._origin = origin

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            if scope["type"] == "lifespan":
                await self._app(scope, receive, send)
            return

        async def protected(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    headers[name] = value
            await send(message)

        refusal = _refusal(scope, self._origin)
        if refusal is not None:
            await JSONResponse({"error": refusal}, 403)(scope, receive, protected)
            return
        with correlated():
            await self._app(scope, receive, protected)
