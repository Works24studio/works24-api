import logging
import time
import uuid
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.redis import atomic_rate_limit

logger = logging.getLogger(__name__)


def _get_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class SecurityHardeningMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        global_rpm: int = 180,
        auth_rpm: int = 30,
        heavy_rpm: int = 20,
        search_rpm: int = 90,
        max_json_body_bytes: int = 1_048_576,  # 1 MB
    ):
        super().__init__(app)
        self.global_rpm = global_rpm
        self.auth_rpm = auth_rpm
        self.heavy_rpm = heavy_rpm
        self.search_rpm = search_rpm
        self.max_json_body_bytes = max_json_body_bytes

    def _classify_route(self, path: str, method: str) -> tuple[str, int]:
        if "/auth/" in path:
            return "auth", self.auth_rpm
        if method == "POST" and (
            path.endswith("/cv/upload")
            or path.endswith("/apply")
            or path.endswith("/support/tickets")
        ):
            return "heavy_write", self.heavy_rpm
        if "/public/jobs" in path or "/ai-match" in path:
            return "search", self.search_rpm
        return "global", self.global_rpm

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)

        start_perf = time.perf_counter()
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        client_ip = _get_client_ip(request)
        path = request.url.path

        # 1. Enforce max body size on non-multipart requests
        content_type = request.headers.get("content-type", "")
        content_length = request.headers.get("content-length")
        if content_length and "multipart/form-data" not in content_type:
            try:
                if int(content_length) > self.max_json_body_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "detail": "The data you submitted is too large. Please reduce the size and try again.",
                            "code": "PAYLOAD_TOO_LARGE",
                        },
                    )
            except ValueError:
                pass

        # 2. Single-roundtrip atomic Lua rate limiting (fail-open if Redis unavailable)
        bucket, limit = self._classify_route(path, request.method)
        window = int(time.time() // 60)
        redis_key = f"rl:ip:{bucket}:{client_ip}:{window}"

        try:
            allowed = await atomic_rate_limit(key=redis_key, limit=limit, window_seconds=65)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": "60", "X-Request-ID": request_id},
                    content={
                        "detail": "You're moving a bit fast! Please wait a moment and try again.",
                        "code": "IP_RATE_LIMITED",
                    },
                )
        except Exception as exc:
            logger.warning("Rate-limiter Redis unavailable (fail-open): %s", exc)

        # 3. Process request & attach OWASP security + timing headers
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start_perf) * 1000, 1)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time"] = f"{elapsed_ms}ms"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Cache-Control"] = "no-store"
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains; preload"
            )

        return response