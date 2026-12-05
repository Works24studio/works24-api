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
    """Enqueues transactional email onto durable Celery worker with direct Resend fallback."""
    if not to_email:
        return

    try:
        if await check_queue_backpressure("notifications"):
            deliver_transactional_email.delay(to_email=to_email, subject=subject, html_body=html_body)
            return
    except Exception as exc:
        logger.warning("Celery enqueue unavailable, falling back to direct Resend HTTP: %s", exc)

    api_key = settings.RESEND_API_KEY
    sender = settings.RESEND_FROM_EMAIL
    if not api_key or api_key.startswith("re_test_placeholder"):
        logger.info("[EMAIL_FALLBACK_DRY_RUN] To=%s | Subject=%s", to_email, subject)
        return

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"from": sender, "to": [to_email], "subject": subject, "html": html_body},
            )
            resp.raise_for_status()
    except Exception as exc:
        logger.error("Failed to send transactional email to %s: %s", to_email, exc)


def build_candidate_applied_email(candidate_name: str, job_title: str, hiring_display: str) -> tuple[str, str]:
    subject = f"Application received: {job_title} at {hiring_display}"
    html = f"""
    <div style="font-family: Arial, sans-serif; color: #111827; max-width: 600px;">
      <h2>Application Submitted</h2>
      <p>Hi {candidate_name},</p>
      <p>Your application for <strong>{job_title}</strong> ({hiring_display}) is now with the hiring team on Works24.</p>
      <p>Track live updates across Applied, Viewed, Shortlisted, and Interview Scheduled anytime in <strong>My Applications</strong>.</p>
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
      <p><strong>Fit Score:</strong> {match_score}%<br/>
      <strong>Summary:</strong> {match_summary}</p>
      <p>Open your Works24 Employer ATS pipeline to review the candidate's profile and CV.</p>
      <p style="color: #6B7280; font-size: 13px;">— Works24 Hiring Pipeline</p>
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
        <p>Good news — your application for <strong>{job_title}</strong> ({hiring_display}) has been <strong>Shortlisted</strong>.</p>
        {f'<p><strong>Note from hiring team:</strong> {candidate_note}</p>' if candidate_note else ''}
        """
    elif new_status == "INTERVIEW_SCHEDULED":
        details = interview_details or {}
        subject = f"Interview scheduled: {job_title} ({hiring_display})"
        body = f"""
        <p>Hi {candidate_name},</p>
        <p>Your interview for <strong>{job_title}</strong> ({hiring_display}) has been scheduled.</p>
        <ul>
          <li><strong>Date &amp; Time:</strong> {details.get('scheduled_for', 'To be confirmed')}</li>
          <li><strong>Format:</strong> {details.get('mode', 'VIDEO')}</li>
          <li><strong>Link / Location:</strong> {details.get('meeting_link_or_address', 'Shared by recruiter')}</li>
          {f"<li><strong>Interviewer:</strong> {details['interviewer_name']}</li>" if details.get('interviewer_name') else ''}
        </ul>
        {f'<p><strong>Notes:</strong> {candidate_note}</p>' if candidate_note else ''}
        """
    elif new_status == "OFFERED":
        subject = f"Offer update for {job_title} ({hiring_display})"
        body = f"""
        <p>Hi {candidate_name},</p>
        <p>Congratulations! Your application for <strong>{job_title}</strong> ({hiring_display}) has moved to <strong>Offered</strong>.</p>
        {f'<p><strong>Details:</strong> {candidate_note}</p>' if candidate_note else ''}
        """
    elif new_status == "HIRED":
        subject = f"Welcome aboard: {job_title} at {hiring_display}"
        body = f"""
        <p>Hi {candidate_name},</p>
        <p>Congratulations — your application for <strong>{job_title}</strong> ({hiring_display}) has been marked as <strong>Hired</strong>.</p>
        {f'<p><strong>Next steps:</strong> {candidate_note}</p>' if candidate_note else ''}
        """
    elif new_status == "REJECTED":
        subject = f"Application update: {job_title} at {hiring_display}"
        body = f"""
        <p>Hi {candidate_name},</p>
        <p>Thank you for applying for <strong>{job_title}</strong> ({hiring_display}). After reviewing your application, the hiring team has chosen to move forward with other candidates for this opening.</p>
        <p>Browse more matching openings on Works24 anytime.</p>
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