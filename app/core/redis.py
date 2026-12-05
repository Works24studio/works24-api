import hashlib
import json
import secrets
from typing import Any
import redis.asyncio as aioredis
from app.core.config import settings

PASSWORD_RESET_OTP_TTL = 600
PASSWORD_RESET_TOKEN_TTL = 600
PASSWORD_RESET_MAX_ATTEMPTS = 5
PASSWORD_RESET_LOCK_TTL = 900

_clean_redis_url = settings.REDIS_URL.split("?", 1)[0]
_redis_pool_kwargs: dict = {
    "decode_responses": True,
    "max_connections": 50,
    "health_check_interval": 30,
}
if _clean_redis_url.startswith("rediss://"):
    _redis_pool_kwargs["ssl_cert_reqs"] = "required"

redis_pool = aioredis.ConnectionPool.from_url(
    _clean_redis_url,
    **_redis_pool_kwargs,
)

_ATOMIC_INCR_EXPIRE_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return current
"""


def get_redis() -> aioredis.Redis:
    return aioredis.Redis(connection_pool=redis_pool)


async def atomic_rate_limit(key: str, limit: int, window_seconds: int) -> bool:
    """Single-roundtrip Redis counter. Returns True if allowed, False if throttled."""
    r = get_redis()
    count = await r.eval(_ATOMIC_INCR_EXPIRE_LUA, 1, key, window_seconds)
    return int(count) <= limit


# --- Read-Through JSON Caching Helpers ---
async def cache_get_json(key: str) -> Any | None:
    try:
        raw = await get_redis().get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


async def cache_set_json(key: str, value: Any, ttl_seconds: int = 60) -> None:
    try:
        await get_redis().setex(key, ttl_seconds, json.dumps(value, default=str))
    except Exception:
        pass


async def cache_delete(*keys: str) -> None:
    if not keys:
        return
    try:
        await get_redis().delete(*keys)
    except Exception:
        pass


async def cache_delete_pattern(pattern: str) -> None:
    try:
        r = get_redis()
        keys = [k async for k in r.scan_iter(match=pattern, count=100)]
        if keys:
            await r.delete(*keys)
    except Exception:
        pass


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def issue_password_reset_otp(
    email: str,
    client_ip: str,
    portal: str,
) -> str | None:
    r = get_redis()
    norm_email = email.strip().lower()
    scope = f"{portal}:{norm_email}"

    if await r.exists(f"pwd_reset:lock:{scope}"):
        raise ValueError("Too many incorrect attempts. Please wait 15 minutes before trying again.")

    if not await atomic_rate_limit(f"rl:pwd_reset:ip:{portal}:{client_ip}", limit=5, window_seconds=900):
        raise ValueError("Too many reset requests from your network. Please try again in a few minutes.")

    cooldown_key = f"pwd_reset:cooldown:{scope}"
    if await r.exists(cooldown_key):
        ttl = max(1, await r.ttl(cooldown_key))
        raise ValueError(f"Please wait {ttl} seconds before requesting a new code.")

    if not await atomic_rate_limit(f"rl:pwd_reset:daily:{scope}", limit=5, window_seconds=86400):
        raise ValueError("You've reached the daily limit for password reset codes. Try again tomorrow.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    pipe = r.pipeline()
    pipe.setex(f"pwd_reset:otp:{scope}", PASSWORD_RESET_OTP_TTL, code)
    pipe.delete(f"pwd_reset:attempts:{scope}")
    pipe.setex(cooldown_key, 60, "1")
    await pipe.execute()
    return code


async def verify_password_reset_otp_and_mint_token(
    email: str,
    code: str,
    portal: str,
) -> str | None:
    r = get_redis()
    norm_email = email.strip().lower()
    scope = f"{portal}:{norm_email}"

    if await r.exists(f"pwd_reset:lock:{scope}"):
        raise ValueError("Password reset is temporarily locked due to repeated incorrect codes. Try again in 15 minutes.")

    otp_key = f"pwd_reset:otp:{scope}"
    stored_code = await r.get(otp_key)
    if not stored_code:
        return None

    if not secrets.compare_digest(stored_code, code.strip()):
        attempts_key = f"pwd_reset:attempts:{scope}"
        attempts = await r.incr(attempts_key)
        if attempts == 1:
            await r.expire(attempts_key, PASSWORD_RESET_OTP_TTL)
        if attempts >= PASSWORD_RESET_MAX_ATTEMPTS:
            await r.delete(otp_key)
            await r.setex(f"pwd_reset:lock:{scope}", PASSWORD_RESET_LOCK_TTL, "1")
            raise ValueError("Too many incorrect codes. Password reset is locked for 15 minutes.")
        return None

    await r.delete(otp_key, f"pwd_reset:attempts:{scope}")
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_reset_token(raw_token)
    await r.setex(f"pwd_reset:token:{portal}:{token_hash}", PASSWORD_RESET_TOKEN_TTL, norm_email)
    return raw_token


async def consume_password_reset_token(raw_token: str, portal: str) -> str | None:
    r = get_redis()
    token_hash = _hash_reset_token(raw_token.strip())
    return await r.getdel(f"pwd_reset:token:{portal}:{token_hash}")


async def generate_and_store_otp(email: str, purpose: str = "verify_email") -> str:
    r = get_redis()
    normalized_email = email.strip().lower()
    cooldown_key = f"otp:cooldown:{purpose}:{normalized_email}"
    otp_key = f"otp:code:{purpose}:{normalized_email}"

    if await r.exists(cooldown_key):
        ttl = max(1, await r.ttl(cooldown_key))
        raise ValueError(f"Please wait {ttl} seconds before requesting another verification code.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    pipe = r.pipeline()
    pipe.setex(otp_key, settings.OTP_EXPIRE_SECONDS, code)
    pipe.setex(cooldown_key, settings.OTP_RESEND_COOLDOWN_SECONDS, "1")
    await pipe.execute()
    return code


async def verify_stored_otp(email: str, code: str, purpose: str = "verify_email") -> bool:
    r = get_redis()
    normalized_email = email.strip().lower()
    otp_key = f"otp:code:{purpose}:{normalized_email}"
    stored = await r.get(otp_key)

    if not stored or not secrets.compare_digest(stored, code.strip()):
        return False

    pipe = r.pipeline()
    pipe.delete(otp_key)
    pipe.setex(f"otp:verified:{purpose}:{normalized_email}", 3600, "1")
    await pipe.execute()
    return True


async def is_email_otp_verified(email: str, purpose: str = "verify_email") -> bool:
    r = get_redis()
    normalized_email = email.strip().lower()
    return bool(await r.exists(f"otp:verified:{purpose}:{normalized_email}"))


async def consume_email_otp_verified(email: str, purpose: str = "verify_email") -> bool:
    r = get_redis()
    normalized_email = email.strip().lower()
    return bool(await r.getdel(f"otp:verified:{purpose}:{normalized_email}"))


async def check_login_rate_limit(identifier: str, max_attempts: int = 10, window_seconds: int = 300) -> bool:
    key = f"ratelimit:login:{identifier.strip().lower()}"
    return await atomic_rate_limit(key=key, limit=max_attempts, window_seconds=window_seconds)