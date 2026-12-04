from app.platform.modules.applications.notifications import send_transactional_email_bg


def build_ticket_created_user_email(
    user_email: str,
    ticket_code: str,
    subject: str,
    category: str,
    sla_hours: int,
) -> tuple[str, str]:
    mail_subject = f"[{ticket_code}] Support request received: {subject}"
    html = f"""
    <div style="font-family: Arial, sans-serif; color: #111827; max-width: 600px;">
      <h2>Works24 Support Ticket Created</h2>
      <p>Hi {user_email},</p>
      <p>We have received your support query and assigned it Ticket ID <strong>{ticket_code}</strong>.</p>
      <ul>
        <li><strong>Ticket ID:</strong> {ticket_code}</li>
        <li><strong>Category:</strong> {category}</li>
        <li><strong>Subject:</strong> {subject}</li>
        <li><strong>Expected First Response:</strong> Within {sla_hours} hours</li>
      </ul>
      <p>You can reply or track live updates anytime in the <strong>Help & Support</strong> section on Works24.</p>
      <p style="color: #6B7280; font-size: 13px;">— Works24 Customer Support</p>
    </div>
    """
    return mail_subject, html


def build_user_replied_staff_email(
    ticket_code: str,
    subject: str,
    requester_email: str,
    reply_preview: str,
) -> tuple[str, str]:
    mail_subject = f"[{ticket_code}] New reply from {requester_email}: {subject}"
    html = f"""
    <div style="font-family: Arial, sans-serif; color: #111827; max-width: 600px;">
      <h2>Customer Replied on Ticket {ticket_code}</h2>
      <p><strong>Requester:</strong> {requester_email}<br/>
      <strong>Subject:</strong> {subject}</p>
      <blockquote style="border-left: 3px solid #2563EB; padding-left: 12px; color: #374151;">
        {reply_preview[:500]}
      </blockquote>
      <p>Open the Works24 Admin CRM Support Queue to respond.</p>
    </div>
    """
    return mail_subject, html


__all__ = [
    "send_transactional_email_bg",
    "build_ticket_created_user_email",
    "build_user_replied_staff_email",
]