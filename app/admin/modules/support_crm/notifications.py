from app.platform.modules.applications.notifications import send_transactional_email_bg


def build_staff_reply_user_email(
    user_email: str,
    ticket_code: str,
    subject: str,
    reply_body: str,
    is_resolved: bool = False,
) -> tuple[str, str]:
    status_line = (
        "Your ticket has been marked as <strong>Resolved</strong>. If you still need help, simply reply on Works24 to reopen it."
        if is_resolved
        else "Our support specialist has replied to your ticket. Log in to Works24 Help & Support to continue the conversation."
    )
    mail_subject = f"[{ticket_code}] {'Resolved: ' if is_resolved else 'Update on: '}{subject}"
    html = f"""
    <div style="font-family: Arial, sans-serif; color: #111827; max-width: 600px;">
      <h2>Works24 Support Update ({ticket_code})</h2>
      <p>Hi {user_email},</p>
      <blockquote style="border-left: 3px solid #2563EB; padding-left: 12px; color: #1F2937; white-space: pre-line;">
        {reply_body}
      </blockquote>
      <p>{status_line}</p>
      <p style="color: #6B7280; font-size: 13px;">— Works24 Customer Support</p>
    </div>
    """
    return mail_subject, html


__all__ = ["send_transactional_email_bg", "build_staff_reply_user_email"]