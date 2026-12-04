from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession


async def log_audit_event(
    db: AsyncSession,
    actor_user_id: UUID | None,
    action: str,
    resource_type: str,
    resource_id: UUID | None = None,
) -> None:
    """
    Writes an immutable entry to AUDIT_LOGS within the caller's DB transaction.
    Import AuditLog locally to prevent circular imports during startup.
    """
    from app.shared.models.audit import AuditLog

    entry = AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
    )
    db.add(entry)