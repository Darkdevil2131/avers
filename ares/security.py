import asyncio
import re
import time
from collections import deque
from threading import Lock
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse
from .pdf_documents import PDF_BYTES, PDF_MAX_MB


def is_pdf_upload(scope):
    return (scope.get("method") == "POST"
            and re.fullmatch(r"/projects/[^/]+/sources/pdf", scope.get("path", "")) is not None)

async def read_pdf_body(request, timeout=15):
    """Read only after the upload route has checked identity and project role."""
    body = bytearray()
    stream = request.stream()
    deadline = time.monotonic() + timeout
    try:
        while True:
            chunk = await asyncio.wait_for(anext(stream), max(0, deadline - time.monotonic()))
            if len(body) + len(chunk) > PDF_BYTES:
                raise HTTPException(413, f"PDF exceeds {PDF_MAX_MB} MB")
            body.extend(chunk)
    except StopAsyncIteration:
        return bytes(body)
    except asyncio.TimeoutError as exc:
        raise HTTPException(408, "Request body timed out") from exc
    except ClientDisconnect as exc:
        raise HTTPException(400, "Upload disconnected") from exc


class BodyLimit:
    def __init__(self, app, limit=512_000, timeout=15):
        self.app, self.limit, self.timeout = app, limit, timeout
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or is_pdf_upload(scope):
            return await self.app(scope, receive, send)
        body = bytearray()
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                message = await asyncio.wait_for(receive(), max(0, deadline - time.monotonic()))
            except asyncio.TimeoutError:
                return await JSONResponse({"detail": "Request body timed out"}, status_code=408)(scope, receive, send)
            if message["type"] == "http.disconnect":
                return
            data = message.get("body", b"")
            if len(body) + len(data) > self.limit:
                return await JSONResponse({"detail": "Request exceeds 512 KB"}, status_code=413)(scope, receive, send)
            body.extend(data)
            if not message.get("more_body", False):
                break
        consumed = False
        async def buffered():
            nonlocal consumed
            if not consumed:
                consumed = True
                payload = bytes(body)
                body.clear()
                return {"type": "http.request", "body": payload, "more_body": False}
            return await receive()
        await self.app(scope, buffered, send)
class RateLimit:
    def __init__(self, count=60, seconds=60, max_identities=4096):
        self.count, self.seconds = count, seconds
        self.max_identities = max_identities
        self.requests = {}
        self.lock = Lock()
        self.next_cleanup = 0
    def allow(self, identity):
        with self.lock:
            now = time.monotonic()
            if now >= self.next_cleanup:
                self.requests = {key: queue for key, queue in self.requests.items()
                                 if queue and queue[-1] > now - self.seconds}
                self.next_cleanup = now + self.seconds
            # Do not evict live buckets: that would let rotating identities reset budgets.
            if identity not in self.requests and len(self.requests) >= self.max_identities:
                return False
            queue = self.requests.setdefault(identity, deque())
            while queue and queue[0] <= now - self.seconds:
                queue.popleft()
            if len(queue) >= self.count:
                return False
            queue.append(now)
            return True


class IngressLimit:
    """Per-process admission bound before buffering bodies or authenticating.

    Identity comes only from the ASGI peer; forwarded headers are not parsed here.
    A trusted proxy must enforce its own distributed limits in production.
    """
    def __init__(self, app, count=6000, seconds=60, concurrent=64, pdf_concurrent=2):
        self.app = app
        self.limiter = RateLimit(count=count, seconds=seconds, max_identities=128)
        self.concurrent = concurrent
        self.active = 0
        self.pdf_concurrent = pdf_concurrent
        self.pdf_active = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        peer = (scope.get("client") or ("unknown", 0))[0]
        if not self.limiter.allow(peer):
            return await JSONResponse({"detail": "Ingress request budget reached"}, status_code=429,
                                      headers={"Retry-After": str(self.limiter.seconds)})(scope, receive, send)
        # No await between testing and incrementing; ASGI calls share this event loop.
        pdf = is_pdf_upload(scope)
        if self.active >= self.concurrent or (pdf and self.pdf_active >= self.pdf_concurrent):
            return await JSONResponse({"detail": "Server is busy"}, status_code=503,
                                      headers={"Retry-After": "1"})(scope, receive, send)
        self.active += 1
        self.pdf_active += int(pdf)
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1
            self.pdf_active -= int(pdf)
