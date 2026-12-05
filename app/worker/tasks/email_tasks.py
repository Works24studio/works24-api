import logging
import httpx

from app.celery_app import celery_app
from app.core.config import settings

logger = logging.getLogger(__name__)


@celery_app.task(
    name="app.worker.tasks.email_tasks.deliver_transactional_email",
    bind=True,
    max_retries=3,
    rate_limit="30/m",
    acks_late=True,
)
def deliver_transactional_email(self, to_email: str, subject: str, html_body: str) -> dict:
    if not to_email:
        return {"status": "skipped", "reason": "empty_recipient"}

    api_key = settings.RESEND_API_KEY
    sender = settings.RESEND_FROM_EMAIL

    if not api_key or api_key.startswith("re_test_placeholder"):
        logger.info("[CELERY_EMAIL_DRY_RUN] To=%s | Subject=%s", to_email, subject)
        return {"status": "dry_run", "to": to_email}

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": sender,
                    "to": [to_email],
                    "subject": subject,
                    "html": html_body,
                },
            )
            if resp.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"Transient Resend HTTP {resp.status_code}: {resp.text[:200]}")
            if resp.status_code >= 400:
                logger.error(
                    "Permanent Resend failure (%s) to %s: %s",
                    resp.status_code,
                    to_email,
                    resp.text[:300],
                )
                return {"status": "failed_permanent", "code": resp.status_code}

            return {"status": "sent", "to": to_email, "resend_id": resp.json().get("id")}
    except Exception as exc:
        countdown = 10 * (6 ** self.request.retries)
        logger.warning(
            "Retrying email to %s (attempt %s/%s) in %ss: %s",
            to_email,
            self.request.retries + 1,
            self.max_retries,
            countdown,
            exc,
        )
        raise self.retry(exc=exc, countdown=countdown)