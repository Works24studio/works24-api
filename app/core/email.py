import asyncio
import resend
from app.core.config import settings

resend.api_key = settings.RESEND_API_KEY


async def send_email(to_email: str, subject: str, html_body: str) -> dict:
    """Dispatches transactional emails via Resend without blocking the event loop."""
    params: resend.Emails.SendParams = {
        "from": settings.RESEND_FROM_EMAIL,
        "to": [to_email.strip()],
        "subject": subject,
        "html": html_body,
    }
    return await asyncio.to_thread(resend.Emails.send, params)


async def send_verification_otp_email(to_email: str, code: str, recipient_name: str = "there") -> dict:
    subject = f"{code} is your Works24 verification code"
    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 520px; margin: 0 auto; color: #111827;">
        <h2 style="color: #0F172A;">Verify your email on Works24</h2>
        <p>Hi {recipient_name},</p>
        <p>Use the verification code below to confirm your email address. This code expires in 10 minutes.</p>
        <div style="background: #F1F5F9; padding: 16px; border-radius: 8px; text-align: center;
                    font-size: 28px; font-weight: bold; letter-spacing: 6px; margin: 20px 0;">
            {code}
        </div>
        <p style="font-size: 13px; color: #64748B;">If you did not request this code, you can safely ignore this email.</p>
    </div>
    """
    return await send_email(to_email, subject, html)


async def send_application_status_email(
    to_email: str,
    candidate_name: str,
    job_title: str,
    company_display_name: str,
    new_status: str,
) -> dict:
    subject = f"Application Update: {job_title} at {company_display_name}"
    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 520px; margin: 0 auto; color: #111827;">
        <h2 style="color: #0F172A;">Application Status Updated</h2>
        <p>Hi {candidate_name},</p>
        <p>Your application for <strong>{job_title}</strong> ({company_display_name}) has moved to:</p>
        <p style="display: inline-block; background: #EFF6FF; color: #1D4ED8; padding: 8px 14px;
                  border-radius: 6px; font-weight: 600;">
            {new_status}
        </p>
        <p style="margin-top: 20px;">
            <a href="{settings.CANDIDATE_PORTAL_URL}/applications"
               style="background: #0F172A; color: #FFFFFF; padding: 10px 18px; text-decoration: none; border-radius: 6px;">
               View My Applications
            </a>
        </p>
    </div>
    """
    return await send_email(to_email, subject, html)

async def send_password_reset_otp_email(to_email: str, code: str, portal_label: str = "Works24") -> None:
    subject = f"{code} is your {portal_label} password reset code"
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 520px; margin: 0 auto; color: #111827;">
        <h2 style="color: #0F172A;">Reset your {portal_label} password</h2>
        <p>We received a request to reset the password for <strong>{to_email}</strong>.</p>
        <p>Use the verification code below. It expires in <strong>10 minutes</strong>:</p>
        <div style="background: #F1F5F9; border-radius: 8px; padding: 16px; text-align: center;
                    font-size: 28px; font-weight: 700; letter-spacing: 6px; margin: 20px 0;">
            {code}
        </div>
        <p style="font-size: 13px; color: #64748B;">
            If you did not request a password reset, you can safely ignore this email—your account remains secure.
        </p>
    </div>
    """
    await send_email(to_email=to_email, subject=subject, html_body=html_body)


async def send_password_changed_alert_email(
    to_email: str,
    changed_at_utc: str,
    masked_ip: str,
    portal_label: str = "Works24",
) -> None:
    subject = f"Security Alert: Your {portal_label} password was changed"
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 520px; margin: 0 auto; color: #111827;">
        <h2 style="color: #B91C1C;">Password Changed</h2>
        <p>The password for your {portal_label} account (<strong>{to_email}</strong>) was successfully updated.</p>
        <ul style="background: #FEF2F2; border-left: 4px solid #DC2626; padding: 12px 20px; list-style: none;">
            <li><strong>Time (UTC):</strong> {changed_at_utc}</li>
            <li><strong>IP Address:</strong> {masked_ip}</li>
        </ul>
        <p>All active sessions across all devices have been signed out automatically.</p>
        <p style="font-size: 13px; color: #64748B;">
            If you did not make this change, contact <strong>security@works24.in</strong> immediately.
        </p>
    </div>
    """
    await send_email(to_email=to_email, subject=subject, html_body=html_body)