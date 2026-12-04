from typing import Literal
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.support_crm.repository import AdminSupportRepository
from app.admin.modules.support_crm.schemas import (
    AdminTicketAssignRequest,
    AdminTicketMessageRequest,
    AdminTicketStatusRequest,
)
from app.admin.modules.support_crm.service import AdminSupportService
from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/support", tags=["Admin CRM Support Helpdesk & Team View"])


@router.get("/team-dashboard", status_code=status.HTTP_200_OK)
async def get_support_team_dashboard(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_SUPPORT_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """Team View Dashboard: Queue KPIs, SLA Breaches, CSAT & per-agent active workload."""
    return await AdminSupportRepository.get_team_dashboard_metrics(db)


@router.get("/tickets", status_code=status.HTTP_200_OK)
async def list_support_queue(
    queue_view: Literal["all", "my_queue", "unassigned", "sla_breached"] = Query(default="all"),
    status_filter: Literal["OPEN", "IN_PROGRESS", "WAITING_ON_USER", "RESOLVED", "CLOSED"] | None = Query(
        default=None, alias="status"
    ),
    priority: Literal["LOW", "MEDIUM", "HIGH", "URGENT"] | None = Query(default=None),
    category: str | None = Query(default=None),
    assigned_to_user_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None, description="Search by TKT-2026-..., subject, or requester email"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_SUPPORT_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    tickets, total = await AdminSupportRepository.list_tickets(
        db=db,
        current_admin_id=admin_user.id,
        queue_view=queue_view,
        status=status_filter,
        priority=priority,
        category=category,
        assigned_to_user_id=assigned_to_user_id,
        search=q,
        limit=limit,
        offset=offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [AdminSupportService.serialize_admin_ticket_summary(t) for t in tickets],
    }


@router.get("/tickets/{ticket_id}", status_code=status.HTTP_200_OK)
async def get_support_ticket_crm_detail(
    ticket_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_SUPPORT_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    ticket = await AdminSupportRepository.get_ticket_full(db, ticket_id)
    if not ticket:
        raise ResourceNotFoundError("Support ticket not found.")
    return AdminSupportService.serialize_admin_ticket_detail(ticket)


@router.patch("/tickets/{ticket_id}/assign", status_code=status.HTTP_200_OK)
async def assign_or_escalate_ticket(
    ticket_id: UUID,
    payload: AdminTicketAssignRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_SUPPORT_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """Agents can self-claim unassigned tickets; Support Leads / Super Admins can assign to any staff."""
    return await AdminSupportService.assign_or_escalate_ticket(
        db=db, ticket_id=ticket_id, actor_admin=admin_user, payload=payload
    )


@router.post("/tickets/{ticket_id}/messages", status_code=status.HTTP_201_CREATED)
async def post_staff_reply_or_internal_note(
    ticket_id: UUID,
    payload: AdminTicketMessageRequest,
    background_tasks: BackgroundTasks,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_SUPPORT_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminSupportService.post_staff_message(
        db=db,
        ticket_id=ticket_id,
        actor_admin=admin_user,
        payload=payload,
        background_tasks=background_tasks,
    )


@router.patch("/tickets/{ticket_id}/status", status_code=status.HTTP_200_OK)
async def update_support_ticket_status(
    ticket_id: UUID,
    payload: AdminTicketStatusRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_SUPPORT_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminSupportService.update_ticket_status(
        db=db, ticket_id=ticket_id, actor_admin=admin_user, payload=payload
    )