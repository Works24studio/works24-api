from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.crm_governance.schemas import (
    InternalStaffCreateRequest,
    InternalStaffRoleUpdateRequest,
    PermanentUserDeleteRequest,
    RevokeSuspensionRequest,
    UserAccountStatusUpdateRequest,
)
from app.admin.modules.crm_governance.service import AdminCrmGovernanceService
from app.celery_app import celery_app
from app.core.audit import log_audit_event
from app.core.database import get_db
from app.core.redis import get_redis
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.audit import AuditLog
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode
from app.worker.tasks.cleanup_tasks import purge_expired_refresh_tokens
from app.worker.tasks.digest_tasks import send_daily_candidate_ai_digests
from app.worker.tasks.job_tasks import auto_expire_past_deadline_jobs
from app.worker.tasks.support_tasks import escalate_sla_breached_tickets

router = APIRouter(tags=["Admin Staff RBAC, User 360° CRM & Audit Logs"])


# --- 1. Internal Staff & Role Management ---
@router.get("/staff", status_code=status.HTTP_200_OK)
async def list_internal_staff_members(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    items = await AdminCrmGovernanceService.list_internal_staff(db)
    return {"total": len(items), "items": items}


@router.post("/staff", status_code=status.HTTP_201_CREATED)
async def create_internal_staff_member(
    payload: InternalStaffCreateRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """Provisions a new SUPPORT_AGENT, SUPPORT_LEAD, or SUPER_ADMIN account."""
    return await AdminCrmGovernanceService.provision_staff_member(
        db=db,
        email=payload.email,
        password=payload.password,
        role_name=payload.role_name,
        actor_admin=admin_user,
    )


@router.patch("/staff/{staff_user_id}/roles", status_code=status.HTTP_200_OK)
async def update_internal_staff_role(
    staff_user_id: UUID,
    payload: InternalStaffRoleUpdateRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminCrmGovernanceService.update_staff_role(
        db=db,
        staff_user_id=staff_user_id,
        new_role_name=payload.role_name,
        actor_admin=admin_user,
    )


# --- 2. Cross-Realm User 360° CRM Management ---
@router.get("/users", status_code=status.HTTP_200_OK)
async def list_all_users(
    account_status: Literal["ACTIVE", "SUSPENDED", "PENDING_VERIFICATION"] | None = Query(default=None),
    role: str | None = Query(
        default=None,
        description="Filter by role: CANDIDATE, EMPLOYER_ADMIN, RECRUITER, SUPPORT_AGENT, etc.",
    ),
    q: str | None = Query(default=None, description="Search by email or phone"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminCrmGovernanceService.list_platform_users(
        db=db,
        account_status=account_status,
        role_filter=role,
        search=q,
        limit=limit,
        offset=offset,
    )


@router.get("/users/{user_id}", status_code=status.HTTP_200_OK)
async def get_user_360_crm_dossier(
    user_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """Returns full User 360° CRM Dossier: Account, Candidate Profile/CV, Companies, and Support Tickets."""
    return await AdminCrmGovernanceService.get_user_360_crm_dossier(db=db, user_id=user_id)


@router.patch("/users/{user_id}/status", status_code=status.HTTP_200_OK)
async def suspend_or_activate_user_account(
    user_id: UUID,
    payload: UserAccountStatusUpdateRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USER_STATUS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminCrmGovernanceService.update_user_account_status(
        db=db,
        target_user_id=user_id,
        new_status=payload.account_status,
        reason=payload.reason,
        actor_admin=admin_user,
    )


@router.post("/users/{user_id}/revoke-suspension", status_code=status.HTTP_200_OK)
async def revoke_user_suspension(
    user_id: UUID,
    payload: RevokeSuspensionRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USER_STATUS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """Dedicated Revoke Suspension action restoring ACTIVE status while preserving all profile data."""
    return await AdminCrmGovernanceService.update_user_account_status(
        db=db,
        target_user_id=user_id,
        new_status="ACTIVE",
        reason=payload.reason,
        actor_admin=admin_user,
    )


@router.delete("/users/{user_id}", status_code=status.HTTP_200_OK)
async def permanently_delete_user_account(
    user_id: UUID,
    payload: PermanentUserDeleteRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USER_STATUS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """MoM Item 2: Permanent user deletion, separate from account suspension."""
    return await AdminCrmGovernanceService.permanently_delete_user(
        db=db,
        target_user_id=user_id,
        confirm_email=payload.confirm_email,
        reason=payload.reason,
        actor_admin=admin_user,
    )


@router.post("/users/{user_id}/revoke-sessions", status_code=status.HTTP_200_OK)
async def force_revoke_user_sessions(
    user_id: UUID,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USER_STATUS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminCrmGovernanceService.revoke_all_user_sessions(
        db=db, target_user_id=user_id, actor_admin=admin_user
    )


# --- 3. System-Wide Audit Log Explorer ---
@router.get("/audit-logs", status_code=status.HTTP_200_OK)
async def explore_system_audit_logs(
    actor_user_id: UUID | None = Query(default=None),
    action: str | None = Query(default=None, description="Filter by action code (e.g., USER_ACCOUNT_SUSPENDED)"),
    resource_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_AUDIT_READ)),
    db: AsyncSession = Depends(get_db),
):
    filters = []
    if actor_user_id:
        filters.append(AuditLog.actor_user_id == actor_user_id)
    if action:
        filters.append(AuditLog.action.ilike(f"%{action.strip()}%"))
    if resource_type:
        filters.append(AuditLog.resource_type == resource_type.strip().upper())

    total = (await db.execute(select(func.count(AuditLog.id)).where(*filters))).scalar_one()
    logs = (
        await db.execute(
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": log.id,
                "actor_user_id": log.actor_user_id,
                "action": log.action,
                "resource_type": log.resource_type,
                "resource_id": log.resource_id,
                "ip_address": getattr(log, "ip_address", None),
                "created_at": log.created_at,
            }
            for log in logs
        ],
    }


@router.get("/system/workers", status_code=status.HTTP_200_OK)
async def get_celery_worker_health(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_AUDIT_READ)),
):
    """Inspects Redis queue depths, Beat schedules, and active Celery workers."""
    r = get_redis()
    queues: dict[str, int] = {}
    try:
        for q_name in ("default", "notifications", "matching", "cv_parsing"):
            queues[q_name] = int(await r.llen(q_name))
    finally:
        await r.aclose()

    active_workers: dict = {}
    try:
        inspector = celery_app.control.inspect(timeout=1.5)
        active_workers = inspector.ping() or {}
    except Exception:
        active_workers = {}

    return {
        "active_workers": list(active_workers.keys()),
        "queue_depths": queues,
        "beat_schedules": list(celery_app.conf.beat_schedule.keys()),
    }


@router.post("/system/workers/trigger/{task_alias}", status_code=status.HTTP_202_ACCEPTED)
async def trigger_scheduled_worker_task(
    task_alias: Literal["auto_expire_jobs", "escalate_sla_tickets", "send_ai_digests", "purge_tokens"],
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """Allows Super Admin to manually enqueue any scheduled Celery job on demand."""
    task_map = {
        "auto_expire_jobs": auto_expire_past_deadline_jobs,
        "escalate_sla_tickets": escalate_sla_breached_tickets,
        "send_ai_digests": send_daily_candidate_ai_digests,
        "purge_tokens": purge_expired_refresh_tokens,
    }
    task_fn = task_map[task_alias]
    async_res = task_fn.delay()

    await log_audit_event(
        db=db,
        actor_user_id=admin_user.id,
        action=f"ADMIN_TRIGGERED_TASK_{task_alias.upper()}",
        resource_type="WORKER_TASK",
        resource_id=None,
    )
    await db.commit()
    return {"task_alias": task_alias, "celery_task_id": async_res.id, "status": "QUEUED"}