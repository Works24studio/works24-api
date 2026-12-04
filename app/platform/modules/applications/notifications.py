import logging
import httpx
from app.core.config import settings
from app.worker.db_runner import check_queue_backpressure
from app.worker.tasks.email_tasks import deliver_transactional_email

logger = logging.getLogger(__name__)


async def send_transactional_email_bg(
    to_email: str,
    subject: str,
    html_body: str,
) -> None:
    """Enqueues transactional email onto durable Celery worker with direct fallback."""
    if not to_email:
        return

    try:
        if await check_queue_backpressure("notifications"):
            deliver_transactional_email.delay(to_email=to_email, subject=subject, html_body=html_body)
            return
    except Exception as exc:
        logger.warning("Celery enqueue unavailable, falling back to direct Resend HTTP: %s", exc)

    # Direct fallback when Celery broker is unreachable in local dev
    api_key = settings.RESEND_API_KEY
    sender = settings.RESEND_FROM_EMAIL
    if not api_key or api_key.startswith("re_test_placeholder"):
        logger.info("[EMAIL_FALLBACK_DRY_RUN] To=%s | Subject=%s", to_email, subject)
        return

    async with httpx.AsyncClient(timeout=10.0) as client:
        await client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"from": sender, "to": [to_email], "subject": subject, "html": html_body},
        )


def build_candidate_applied_email(candidate_name: str, job_title: str, hiring_display: str) -> tuple[str, str]:
    subject = f"Application received: {job_title} at {hiring_display}"
    html = f"""
    <div style="font-family: Arial, sans-serif; color: #111827; max-width: 600px;">
      <h2>Application Submitted</h2>
      <p>Hi {candidate_name},</p>
      <p>Your application for <strong>{job_title}</strong> ({hiring_display}) has been submitted on Works24.</p>
      <p>You can track live status updates (Applied, Viewed, Shortlisted, Interview Scheduled) anytime in <strong>My Applications</strong>.</p>
      <p style="color: #6B7280; font-size: 13px;">— Team Works24</p>
    </div>
    """
    return subject, html


def build_recruiter_new_applicant_email(
    job_title: str,
    candidate_name: str,
    match_score: int,
    match_summary: str,
) -> tuple[str, str]:
    subject = f"New applicant ({match_score}% match) for {job_title}"
    html = f"""
    <div style="font-family: Arial, sans-serif; color: #111827; max-width: 600px;">
      <h2>New Candidate Application</h2>
      <p><strong>{candidate_name}</strong> applied for <strong>{job_title}</strong>.</p>
      <p><strong>AI Fit Score:</strong> {match_score}%<br/>
      <strong>Match Summary:</strong> {match_summary}</p>
      <p>Log in to your Works24 Employer ATS dashboard to review their profile and CV.</p>
      <p style="color: #6B7280; font-size: 13px;">— Works24 Hiring Intelligence</p>
    </div>
    """
    return subject, html


def build_candidate_stage_update_email(
    candidate_name: str,
    job_title: str,
    hiring_display: str,
    new_status: str,
    interview_details: dict | None = None,
    candidate_note: str | None = None,
) -> tuple[str, str] | None:
    if new_status == "SHORTLISTED":
        subject = f"You've been shortlisted for {job_title}"
        body = f"""
        <p>Hi {candidate_name},</p>
        <p>Great news! Your application for <strong>{job_title}</strong> ({hiring_display}) has been <strong>Shortlisted</strong> by the hiring team.</p>
        {f'<p><strong>Note from recruiter:</strong> {candidate_note}</p>' if candidate_note else ''}
        """
    elif new_status == "INTERVIEW_SCHEDULED":
        details = interview_details or {}
        subject = f"Interview scheduled: {job_title} ({hiring_display})"
        body = f"""
        <p>Hi {candidate_name},</p>
        <p>Your interview for <strong>{job_title}</strong> ({hiring_display}) has been scheduled.</p>
        <ul>
          <li><strong>Date & Time:</strong> {details.get('scheduled_for', 'To be confirmed')}</li>
          <li><strong>Mode:</strong> {details.get('mode', 'VIDEO')}</li>
          <li><strong>Meeting Link / Venue:</strong> {details.get('meeting_link_or_address', 'Shared by recruiter')}</li>
          {f"<li><strong>Interviewer:</strong> {details['interviewer_name']}</li>" if details.get('interviewer_name') else ''}
        </ul>
        {f'<p><strong>Instructions:</strong> {candidate_note}</p>' if candidate_note else ''}
        """
    elif new_status == "OFFERED":
        subject = f"Offer update for {job_title} ({hiring_display})"
        body = f"""
        <p>Hi {candidate_name},</p>
        <p>Congratulations! Your application status for <strong>{job_title}</strong> ({hiring_display}) has been updated to <strong>Offered</strong>.</p>
        {f'<p><strong>Details:</strong> {candidate_note}</p>' if candidate_note else ''}
        """
    elif new_status == "REJECTED":
        subject = f"Application update: {job_title} at {hiring_display}"
        body = f"""
        <p>Hi {candidate_name},</p>
        <p>Thank you for applying for <strong>{job_title}</strong> ({hiring_display}). After careful review, the hiring team has decided to move forward with other candidates for this role.</p>
        <p>Explore more matching roles on Works24 using <strong>AI Match Jobs</strong>.</p>
        """
    else:
        return None

    html = f"""
    <div style="font-family: Arial, sans-serif; color: #111827; max-width: 600px;">
      {body}
      <p style="color: #6B7280; font-size: 13px;">— Team Works24</p>
    </div>
    """
    return subject, html