from typing import Literal
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError
from app.platform.modules.support.constants import RELATED_RESOURCE_TYPES, TICKET_CATEGORIES, TICKET_PRIORITIES
from app.platform.modules.support.repository import UserSupportRepository
from app.platform.modules.support.schemas import (
    SupportTicketCloseRequest,
    SupportTicketCreateRequest,
    SupportTicketReplyRequest,
)
from app.platform.modules.support.service import UserSupportService
from app.shared.guards.platform_guard import get_current_platform_user
from app.shared.models.user import User

router = APIRouter(prefix="/support", tags=["Platform Customer Support Helpdesk"])


@router.get("/options", status_code=status.HTTP_200_OK)
async def get_support_form_options():
    return {
        "categories": TICKET_CATEGORIES,
        "priorities": TICKET_PRIORITIES,
        "related_resource_types": RELATED_RESOURCE_TYPES,
    }


@router.post("/tickets", status_code=status.HTTP_201_CREATED)
async def create_support_ticket(
    payload: SupportTicketCreateRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    """Any authenticated Candidate, Employer, or Agency user can generate a Ticket ID (TKT-2026-XXXXXX)."""
    return await UserSupportService.create_ticket(
        db=db, user=current_user, payload=payload, background_tasks=background_tasks
    )


@router.get("/tickets", status_code=status.HTTP_200_OK)
async def list_my_support_tickets(
    status_filter: Literal["OPEN", "IN_PROGRESS", "WAITING_ON_USER", "RESOLVED", "CLOSED"] | None = Query(
        default=None, alias="status"
    ),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    tickets, total = await UserSupportRepository.list_user_tickets(
        db=db, user_id=current_user.id, status=status_filter, limit=limit, offset=offset
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [UserSupportService.serialize_ticket_summary(t) for t in tickets],
    }


@router.get("/tickets/{ticket_code}", status_code=status.HTTP_200_OK)
async def get_my_ticket_conversation(
    ticket_code: str,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    ticket = await UserSupportRepository.get_user_ticket_by_code(db, ticket_code, current_user.id)
    if not ticket:
        raise ResourceNotFoundError("Support ticket not found.")
    return UserSupportService.serialize_ticket_thread(ticket)


@router.post("/tickets/{ticket_code}/messages", status_code=status.HTTP_201_CREATED)
async def reply_to_my_ticket(
    ticket_code: str,
    payload: SupportTicketReplyRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await UserSupportService.reply_to_ticket(
        db=db,
        user=current_user,
        ticket_code=ticket_code,
        payload=payload,
        background_tasks=background_tasks,
    )


@router.post("/tickets/{ticket_code}/reopen", status_code=status.HTTP_200_OK)
async def reopen_my_ticket(
    ticket_code: str,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await UserSupportService.reopen_ticket(db=db, user=current_user, ticket_code=ticket_code)


@router.post("/tickets/{ticket_code}/close", status_code=status.HTTP_200_OK)
async def close_my_ticket(
    ticket_code: str,
    payload: SupportTicketCloseRequest = SupportTicketCloseRequest(),
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await UserSupportService.close_ticket_with_csat(
        db=db, user=current_user, ticket_code=ticket_code, payload=payload
    )