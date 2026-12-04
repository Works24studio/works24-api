import hashlib
import secrets
import redis.asyncio as aioredis
from app.core.config import settings

PASSWORD_RESET_OTP_TTL = 600          # 10 minutes
PASSWORD_RESET_TOKEN_TTL = 600        # 10 minutes
PASSWORD_RESET_MAX_ATTEMPTS = 5       # Max wrong OTP guesses before lock
PASSWORD_RESET_LOCK_TTL = 900         # 15-minute lockout

# Strip ?ssl_cert_reqs=... if present on REDIS_URL because redis.asyncio expects ssl_cert_reqs as kwarg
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


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def issue_password_reset_otp(
    email: str,
    client_ip: str,
    portal: str,  # "platform" | "admin"
) -> str | None:
    """
    Enforces IP rate limit (5 / 15m), email cooldown (60s), daily email cap (5 / 24h),
    and lockout checks. Returns 6-digit OTP if allowed, or None if suppressed.
    """
    r = get_redis()
    norm_email = email.strip().lower()
    scope = f"{portal}:{norm_email}"

    # 1. Check active brute-force lockout
    if await r.exists(f"pwd_reset:lock:{scope}"):
        raise ValueError("Too many failed attempts. Password reset is temporarily locked for 15 minutes.")

    # 2. Per-IP sliding limit (max 5 requests per 15 mins)
    ip_key = f"rl:pwd_reset:ip:{portal}:{client_ip}"
    ip_count = await r.incr(ip_key)
    if ip_count == 1:
        await r.expire(ip_key, 900)
    if ip_count > 5:
        raise ValueError("Too many password reset requests from this IP. Try again later.")

    # 3. Per-email 60s resend cooldown
    cooldown_key = f"pwd_reset:cooldown:{scope}"
    if await r.exists(cooldown_key):
        raise ValueError("Please wait 60 seconds before requesting another reset code.")

    # 4. Per-email 24-hour cap (max 5 emails/day)
    daily_key = f"rl:pwd_reset:daily:{scope}"
    daily_count = await r.incr(daily_key)
    if daily_count == 1:
        await r.expire(daily_key, 86400)
    if daily_count > 5:
        raise ValueError("Maximum daily password reset limit reached for this email.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    await r.setex(f"pwd_reset:otp:{scope}", PASSWORD_RESET_OTP_TTL, code)
    await r.delete(f"pwd_reset:attempts:{scope}")
    await r.setex(cooldown_key, 60, "1")
    return code


async def verify_password_reset_otp_and_mint_token(
    email: str,
    code: str,
    portal: str,
) -> str | None:
    """
    Verifies the 6-digit reset OTP using constant-time comparison, enforces a 5-attempt
    lockout, deletes the OTP, and issues a single-use cryptographic reset_token.
    """
    r = get_redis()
    norm_email = email.strip().lower()
    scope = f"{portal}:{norm_email}"

    if await r.exists(f"pwd_reset:lock:{scope}"):
        raise ValueError("Password reset locked due to repeated invalid attempts. Try again in 15 minutes.")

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
            raise ValueError("Maximum verification attempts exceeded. Locked for 15 minutes.")
        return None

    # OTP valid -> consume OTP immediately and issue single-use reset token
    await r.delete(otp_key, f"pwd_reset:attempts:{scope}")
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_reset_token(raw_token)
    await r.setex(f"pwd_reset:token:{portal}:{token_hash}", PASSWORD_RESET_TOKEN_TTL, norm_email)
    return raw_token


async def consume_password_reset_token(raw_token: str, portal: str) -> str | None:
    """
    Atomically retrieves and deletes (GETDEL) the single-use reset token.
    Returns the bound email if valid, or None if invalid/expired/already used.
    """
    r = get_redis()
    token_hash = _hash_reset_token(raw_token.strip())
    redis_key = f"pwd_reset:token:{portal}:{token_hash}"
    email = await r.getdel(redis_key)
    return email


def get_redis() -> aioredis.Redis:
    return aioredis.Redis(connection_pool=redis_pool)


async def generate_and_store_otp(email: str, purpose: str = "verify_email") -> str:
    """
    Generates a 6-digit OTP, enforces resend cooldown, and stores it in Redis.
    Raises ValueError if cooldown is still active.
    """
    r = get_redis()
    normalized_email = email.strip().lower()
    cooldown_key = f"otp:cooldown:{purpose}:{normalized_email}"
    otp_key = f"otp:code:{purpose}:{normalized_email}"

    if await r.exists(cooldown_key):
        ttl = await r.ttl(cooldown_key)
        raise ValueError(f"Please wait {ttl} seconds before requesting a new code.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    pipe = r.pipeline()
    pipe.setex(otp_key, settings.OTP_EXPIRE_SECONDS, code)
    pipe.setex(cooldown_key, settings.OTP_RESEND_COOLDOWN_SECONDS, "1")
    await pipe.execute()
    return code


async def verify_stored_otp(email: str, code: str, purpose: str = "verify_email") -> bool:
    """Validates and consumes a 6-digit OTP from Redis."""
    r = get_redis()
    normalized_email = email.strip().lower()
    otp_key = f"otp:code:{purpose}:{normalized_email}"
    stored = await r.get(otp_key)

    if not stored or not secrets.compare_digest(stored, code.strip()):
        return False

    await r.delete(otp_key)
    await r.setex(f"otp:verified:{purpose}:{normalized_email}", 3600, "1")
    return True


async def is_email_otp_verified(email: str, purpose: str = "verify_email") -> bool:
    r = get_redis()
    normalized_email = email.strip().lower()
    return bool(await r.exists(f"otp:verified:{purpose}:{normalized_email}"))


async def check_login_rate_limit(identifier: str, max_attempts: int = 10, window_seconds: int = 300) -> bool:
    """Returns True if within rate limit, False if throttled."""
    r = get_redis()
    key = f"ratelimit:login:{identifier.strip().lower()}"
    count = await r.incr(key)
    if count == 1:
        await r.expire(key, window_seconds)
    return count <= max_attempts