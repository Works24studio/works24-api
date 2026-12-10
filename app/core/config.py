from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "Works24 API"
    APP_ENV: str = "development"
    API_V1_PREFIX: str = "/api/v1"

    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    CANDIDATE_PORTAL_URL: str = "https://works24-frontend.vercel.app"
    EMPLOYER_PORTAL_URL: str = "https://works24-frontend.vercel.app"
    ADMIN_PORTAL_URL: str = "https://works24-frontend.vercel.app"
    EXTRA_CORS_ORIGINS: str = "http://localhost:3000,https://works24.in,https://www.works24.in"

    DATABASE_URL: str
    SYNC_DATABASE_URL: str

    REDIS_URL: str
    CELERY_BROKER_URL: str
    CELERY_RESULT_BACKEND: str

    # Resend Email Configuration (No Webhooks)
    RESEND_API_KEY: str
    RESEND_FROM_EMAIL: str = "Works24 <noreply@works24.in>"

    # Cloudinary Storage Configuration (Strict PDF & DOCX Resumes)
    CLOUDINARY_CLOUD_NAME: str
    CLOUDINARY_API_KEY: str
    CLOUDINARY_API_SECRET: str
    CLOUDINARY_CV_FOLDER: str = "works24/resumes"
    CLOUDINARY_LOGO_FOLDER: str = "works24/company-logos"

    MAX_CV_FILE_SIZE_BYTES: int = 5 * 1024 * 1024  # 5 MB
    MAX_LOGO_FILE_SIZE_BYTES: int = 2 * 1024 * 1024  # 2 MB
    OTP_EXPIRE_SECONDS: int = 600  # 10 minutes
    OTP_RESEND_COOLDOWN_SECONDS: int = 60

    OPENAI_API_KEY: str | None = None

    # Cashfree Payment Gateway Configuration (Loaded strictly from .env / Render env)
    CASHFREE_ENV: str = "PRODUCTION"  # SANDBOX | PRODUCTION
    CASHFREE_CLIENT_ID: str
    CASHFREE_CLIENT_SECRET: str
    CASHFREE_API_VERSION: str = "2023-08-01"
    CASHFREE_WEBHOOK_SECRET: str | None = None  # Defaults to CASHFREE_CLIENT_SECRET

    # Optional External GSTIN Verification API
    GSTIN_LOOKUP_API_URL: str | None = None
    GSTIN_LOOKUP_API_KEY: str | None = None

    # Legal Entity & GST Details (Works24 is owned and operated by VAM)
    WORKS24_LEGAL_NAME: str = "VAM Capital Advisors Private Limited"
    WORKS24_BRAND_NAME: str = "Works24"
    WORKS24_GSTIN: str = "09AAKCV9458L1ZA"
    WORKS24_REGISTERED_STATE: str = "Uttar Pradesh"
    WORKS24_REGISTERED_STATE_CODE: str = "09"
    WORKS24_REGISTERED_ADDRESS: str = "Manaar Tower, B28, Sector 132, Noida, Uttar Pradesh – 201301, India"
    WORKS24_SAC_CODE: str = "998365"  # Placement & Recruitment Services

    @field_validator(
        "CANDIDATE_PORTAL_URL",
        "EMPLOYER_PORTAL_URL",
        "ADMIN_PORTAL_URL",
        mode="before",
    )
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        if isinstance(v, str):
            return v.strip().strip('"').strip("'").rstrip("/")
        return v

    @field_validator(
        "CASHFREE_ENV",
        "CASHFREE_CLIENT_ID",
        "CASHFREE_CLIENT_SECRET",
        "CASHFREE_API_VERSION",
        "WORKS24_GSTIN",
        "WORKS24_REGISTERED_STATE_CODE",
        "WORKS24_SAC_CODE",
        mode="before",
    )
    @classmethod
    def strip_quotes_and_spaces(cls, v: str) -> str:
        if isinstance(v, str):
            return v.strip().strip('"').strip("'")
        return v

    @property
    def cors_origins_list(self) -> list[str]:
        raw = [
            self.CANDIDATE_PORTAL_URL,
            self.EMPLOYER_PORTAL_URL,
            self.ADMIN_PORTAL_URL,
            *(o.strip().rstrip("/") for o in self.EXTRA_CORS_ORIGINS.split(",") if o.strip()),
        ]
        seen: set[str] = set()
        origins: list[str] = []
        for origin in raw:
            if origin and origin not in seen:
                seen.add(origin)
                origins.append(origin)
        return origins

    @field_validator("REDIS_URL", "CELERY_BROKER_URL", "CELERY_RESULT_BACKEND", mode="before")
    @classmethod
    def sanitize_redis_urls(cls, v: str) -> str:
        if not isinstance(v, str):
            return v
        cleaned = v.strip().strip('"').strip("'")
        if "rediss://" in cleaned:
            cleaned = "rediss://" + cleaned.split("rediss://", 1)[1]
        elif "redis://" in cleaned:
            cleaned = "redis://" + cleaned.split("redis://", 1)[1]
        elif cleaned.startswith("https://") and "upstash.io" in cleaned:
            cleaned = "rediss://" + cleaned.removeprefix("https://")
        return cleaned

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()