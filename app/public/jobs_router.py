from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError
from app.core.security import decode_access_token
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.jobs.matching_engine import compute_skill_gap
from app.platform.modules.jobs.repository import JobRepository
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
        return (await db.execute(select(User).where(User.id == user_id, User.account_status == "ACTIVE"))).scalar_one_or_none()
    except Exception:
        return None


@router.get("", status_code=status.HTTP_200_OK)
async def browse_public_jobs(
    q: str | None = Query(default=None, description="Keyword in job title, description, or department"),
    location: str | None = Query(default=None, description="City filter (includes Remote roles)"),
    workplace_type: Literal["ONSITE", "HYBRID", "REMOTE"] | None = Query(default=None),
    experience_range: Literal["FRESHER", "0_1", "1_3", "3_5", "5_10", "10_PLUS"] | None = Query(default=None),
    department: str | None = Query(default=None),
    employment_type: Literal["FULL_TIME", "PART_TIME", "CONTRACT", "INTERNSHIP"] | None = Query(default=None),
    min_salary_lpa: float | None = Query(default=None, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """Guest & Candidate public job search (returns only PUBLISHED, non-expired listings)."""
    jobs, total = await JobRepository.search_public_published_jobs(
        db=db,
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
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [JobService.serialize_public_job_card(j) for j in jobs],
    }


@router.get("/{job_id}", status_code=status.HTTP_200_OK)
async def get_public_job_detail(
    job_id: UUID,
    optional_user: User | None = Depends(_resolve_optional_candidate_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Job Detail Page:
      - Guests receive full JD, agency confidentiality masking, and Login CTAs.
      - Logged-in Candidates also receive live Skill Gap Check ('You have X. This role also asks for Y.').
    """
    job = await JobRepository.get_public_job_by_id(db, job_id)
    if not job:
        raise ResourceNotFoundError("Job posting not found or no longer active.")

    job.views_count += 1
    await db.commit()

    detail = JobService.serialize_public_job_card(job)
    detail.update(
        {
            "job_description": job.job_description,
            "required_languages": job.required_languages or [],
            "industry_experience": job.industry_experience or [],
            "travel_required": job.travel_required,
            "views_count": job.views_count,
        }
    )

    if optional_user:
        profile = await CandidateRepository.get_profile_by_user_id(db, optional_user.id)
        if profile:
            detail["skill_gap"] = compute_skill_gap(profile, job)
            detail["guest_cta"] = None
        else:
            detail["skill_gap"] = {"auth_required": False, "summary_copy": "Complete your candidate profile to unlock Skill Gap Check."}
            detail["guest_cta"] = None
    else:
        detail["skill_gap"] = {
            "auth_required": True,
            "summary_copy": "Log in as a Job Seeker to see which skills you already match and which skills to add.",
        }
        detail["guest_cta"] = {
            "login_to_apply": "/login?intent=apply",
            "login_for_skill_gap": "/login?intent=skill_gap",
        }

    return detail