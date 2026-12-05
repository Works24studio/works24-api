# app/platform/modules/jobs/public_router.py
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import decode_access_token
from app.platform.modules.jobs.service import JobService
from app.shared.models.user import User

router = APIRouter(prefix="/public/jobs", tags=["Public Guest Job Discovery"])
optional_bearer = HTTPBearer(auto_error=False)


async def _resolve_optional_candidate_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(optional_bearer),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    if not credentials or not credentials.credentials:
        return None
    try:
        payload = decode_access_token(credentials.credentials)
        if payload.get("aud") != "works24-platform":
            return None
        user_id = UUID(payload["sub"])
        return (
            await db.execute(select(User).where(User.id == user_id, User.account_status == "ACTIVE"))
        ).scalar_one_or_none()
    except Exception:
        return None


@router.get("", status_code=status.HTTP_200_OK)
async def browse_public_jobs(
    q: str | None = Query(default=None, description="Keyword in job title, skills, company, or department"),
    location: str | None = Query(default=None, description="City filter (includes Remote roles)"),
    workplace_type: Literal["ONSITE", "HYBRID", "REMOTE"] | None = Query(default=None),
    experience_range: Literal["FRESHER", "0_1", "1_3", "3_5", "5_10", "10_PLUS"] | None = Query(default=None),
    department: str | None = Query(default=None),
    employment_type: Literal["FULL_TIME", "PART_TIME", "CONTRACT", "INTERNSHIP"] | None = Query(default=None),
    min_salary_lpa: float | None = Query(default=None, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    optional_user: User | None = Depends(_resolve_optional_candidate_user),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.search_public_jobs_with_user_state(
        db=db,
        optional_user=optional_user,
        q=q,
        location=location,
        workplace_type=workplace_type,
        experience_range=experience_range,
        department=department,
        employment_type=employment_type,
        min_salary_lpa=min_salary_lpa,
        limit=limit,
        offset=offset,
    )


@router.get("/{job_id}", status_code=status.HTTP_200_OK)
async def get_public_job_detail(
    job_id: UUID,
    optional_user: User | None = Depends(_resolve_optional_candidate_user),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.get_public_job_detail_hydrated(
        db=db,
        job_id=job_id,
        optional_user=optional_user,
    )