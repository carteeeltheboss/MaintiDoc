"""Loopback web identities and document scopes shared by every HTTP client."""
from base64 import b64decode
from dataclasses import dataclass
from functools import lru_cache
from hmac import compare_digest
import json
import logging
import os
from time import perf_counter

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse


@dataclass(frozen=True)
class Identity:
    name: str
    role: str
    documents: tuple[str, ...]

    def allows(self, source):
        return isinstance(source, str) and ("*" in self.documents or source in self.documents)


PUBLIC_WORKSPACE = Identity("public-workspace", "public", ("manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf",))


@lru_cache(maxsize=4)
def identities(raw):
    entries = json.loads(raw or "{}")
    result = []
    for name, entry in entries.items():
        role, secret, documents = entry["role"], entry["secret"], entry["documents"]
        if (not name or role not in {"viewer", "technician", "approver", "admin"}
                or not isinstance(secret, str) or len(secret) < 24
                or not isinstance(documents, list) or any(not isinstance(doc, str) for doc in documents)):
            raise ValueError("Invalid MaintiDoc identity configuration")
        result.append((Identity(name, role, tuple(documents)), secret.encode()))
    return result


class AccessControl:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/health":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        scheme, _, credential = headers.get(b"authorization", b"").partition(b" ")
        user = b""
        try:
            if len(credential) > 4096:
                raise ValueError
            if scheme.lower() == b"basic":
                user, separator, credential = b64decode(credential, validate=True).partition(b":")
                if not separator:
                    raise ValueError
            elif scheme.lower() != b"bearer":
                raise ValueError
            entries = identities(os.environ.get("MAINTIDOC_IDENTITIES", "{}"))
        except (TypeError, ValueError, KeyError, AttributeError):
            entries = []
        for identity, secret in entries:
            name_matches = scheme.lower() == b"bearer" or compare_digest(user, identity.name.encode())
            if compare_digest(credential, secret) and name_matches:
                scope.setdefault("state", {})["identity"] = identity
                started = perf_counter()

                async def observe(message):
                    if message["type"] == "http.response.start":
                        endpoint = scope.get("endpoint")
                        logging.getLogger("uvicorn.error").info(json.dumps({
                            "event": "http_request", "endpoint": getattr(endpoint, "__name__", None),
                            "status": message["status"], "duration_ms": round((perf_counter() - started) * 1000),
                        }))
                        message["headers"] = [*message.get("headers", []), (b"cache-control", b"no-store")]
                    await send(message)

                return await self.app(scope, receive, observe)
        path, method = scope["path"], scope["method"]
        public_read = method in {"GET", "HEAD"} and (
            path in {"/", "/app", "/api/library"} or path.startswith(("/pdf/", "/image/"))
        )
        public_turn = method == "POST" and path in {"/api/live-ticket", "/api/search"}
        if not headers.get(b"authorization") and (public_read or public_turn):
            scope.setdefault("state", {})["identity"] = PUBLIC_WORKSPACE

            async def no_store(message):
                if message["type"] == "http.response.start":
                    message["headers"] = [*message.get("headers", []), (b"cache-control", b"no-store")]
                await send(message)

            return await self.app(scope, receive, no_store)
        await JSONResponse({"error": "Authentication required"}, status_code=401,
                           headers={"WWW-Authenticate": 'Basic realm="MaintiDoc"',
                                    "Cache-Control": "no-store"})(scope, receive, send)


def require(request, *, roles=None, source=None):
    identity = request.state.identity
    if roles is not None and identity.role not in roles:
        raise HTTPException(403, "Action not permitted.")
    if source is not None and not identity.allows(source):
        raise HTTPException(404, "Document not available.")
    return identity


if __name__ == "__main__":
    if not identities(os.environ.get("MAINTIDOC_IDENTITIES", "{}")):
        raise SystemExit("Set MAINTIDOC_IDENTITIES in .env.")
