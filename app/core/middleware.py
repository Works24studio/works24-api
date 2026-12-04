import logging
import time
import uuid
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.redis import get_redis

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
        global_rpm: int = 120,
        auth_rpm: int = 20,
        heavy_rpm: int = 15,
        search_rpm: int = 60,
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
        # Always let CORS preflight OPTIONS pass straight through without rate-limiting
        if request.method == "OPTIONS":
            return await call_next(request)

        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        client_ip = _get_client_ip(request)
        path = request.url.path

        # 1. Enforce max body size on non-multipart (JSON) requests
        content_type = request.headers.get("content-type", "")
        content_length = request.headers.get("content-length")
        if content_length and "multipart/form-data" not in content_type:
            try:
                if int(content_length) > self.max_json_body_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "detail": "Request payload too large.",
                            "code": "PAYLOAD_TOO_LARGE",
                        },
                    )
            except ValueError:
                pass

        # 2. Redis IP-based sliding window rate limiting (fail-open if Redis is unavailable)
        bucket, limit = self._classify_route(path, request.method)
        window = int(time.time() // 60)
        redis_key = f"rl:ip:{bucket}:{client_ip}:{window}"

        try:
            r = get_redis()
            current_count = await r.incr(redis_key)
            if current_count == 1:
                await r.expire(redis_key, 65)

            if current_count > limit:
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": "60", "X-Request-ID": request_id},
                    content={
                        "detail": "Too many requests from this IP. Please slow down.",
                        "code": "IP_RATE_LIMITED",
                    },
                )
        except Exception as exc:
            logger.warning("Rate-limiter Redis unavailable (fail-open): %s", exc)

        # 3. Process request & attach OWASP security headers
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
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