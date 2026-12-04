import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID
import re

from jose import JWTError, jwt
from passlib.context import CryptContext
from app.core.config import settings

PASSWORD_POLICY_REGEX = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,128}$")
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def validate_password_strength(password: str) -> str:
    if not PASSWORD_POLICY_REGEX.match(password):
        raise ValueError(
            "Password must be 8–128 characters and include at least one uppercase letter, "
            "one lowercase letter, one number, and one special character."
        )
    return password


def mask_ip_address(ip: str | None) -> str:
    if not ip or ip == "unknown":
        return "Unknown"
    if "." in ip:
        parts = ip.split(".")
        return f"{parts[0]}.{parts[1]}.*.*" if len(parts) == 4 else ip
    if ":" in ip:
        parts = ip.split(":")
        return f"{parts[0]}:{parts[1]}:****" if len(parts) >= 2 else ip
    return ip

def hash_password(plain_password: str) -> str:
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    return pwd_context.verify(plain_password, password_hash)


def create_access_token(
    subject: str | UUID,
    extra_claims: dict[str, Any] | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": "access",
        "iat": now,
        "exp": expire,
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token() -> tuple[str, str, datetime]:
    """
    Returns (raw_token, sha256_token_hash, expires_at).
    Store sha256_token_hash in REFRESH_TOKENS.token_hash; return raw_token to client.
    """
    raw_token = secrets.token_urlsafe(48)
    token_hash = hash_refresh_token(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    return raw_token, token_hash, expires_at


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"verify_aud": False},
        )
        if payload.get("type") != "access" or not payload.get("sub"):
            raise JWTError("Invalid token payload")
        return payload
    except JWTError as exc:
        raise ValueError("Invalid or expired authentication token") from exc


def mask_email(email: str | None) -> str | None:
    """Formats 'shivam@domain.com' -> 'sh****@domain.com' per CV comparison spec."""
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    visible = local[:2] if len(local) >= 2 else local[:1]
    return f"{visible}****@{domain}"


def mask_phone(phone: str | None) -> str | None:
    """Formats '+919876544321' -> '+91 ******4321' per CV comparison spec."""
    if not phone:
        return phone
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 4:
        return "******"
    last4 = digits[-4:]
    prefix = "+91 " if phone.startswith("+91") or len(digits) == 12 else ""
    return f"{prefix}******{last4}"