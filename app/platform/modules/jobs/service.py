from datetime import date
import hashlib
import json
import re
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.redis import cache_delete, cache_delete_pattern, cache_get_json, cache_set_json, get_redis
from app.platform.modules.billing.service import PlatformBillingService
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.jobs.constants import (
    DEPARTMENTS,
    EXPERIENCE_RANGES,
    JOB_EMPLOYMENT_TYPES,
    MAX_NOTICE_PERIODS,
    WORK_SHIFT_OPTIONS,
    WORKFORCE_TRACKS,
    WORKING_DAYS_OPTIONS,
    WORKPLACE_TYPES,
)
from app.platform.modules.jobs.matching_engine import compute_skill_gap, score_job_for_candidate
from app.platform.modules.jobs.repository import JobRepository
from app.platform.modules.jobs.schemas import (
    ClientCompanyCreateRequest,
    JobAlertPreferenceRequest,
    JobDraftRequest,
    JobLifecycleStatusRequest,
    JobPublishRequest,
)
from app.platform.modules.notifications.service import NotificationService
from app.shared.intelligence.normalizers import normalize_skill_tag
from app.shared.models.company import Company
from app.shared.models.job import AgencyClientCompany, CandidateJobAlertPreference, Job
from app.shared.models.user import User


def _build_unique_slug(title: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "job"
    return f"{clean[:80]}-{uuid4().hex[:8]}"


def _normalize_skills_list(raw_skills: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for s in raw_skills:
        canon = normalize_skill_tag(s)
        if canon and canon.lower() not in seen:
            seen.add(canon.lower())
            result.append(canon)
    return result


class JobService:
    @staticmethod
    async def _invalidate_job_caches(company_id: UUID | None = None) -> None:
        await cache_delete_pattern("public:jobs:*")
        await cache_delete_pattern("candidate:ai_match:*")
        await cache_delete_pattern("admin:job_gov:*")
        if company_id:
            await cache_delete_pattern(f"employer:jobs:{company_id}:*")

    @staticmethod
    def get_form_options() -> dict:
        return {
            "departments": DEPARTMENTS,
            "workforce_tracks": WORKFORCE_TRACKS,
            "employment_types": JOB_EMPLOYMENT_TYPES,
            "workplace_types": WORKPLACE_TYPES,
            "experience_ranges": EXPERIENCE_RANGES,
            "max_notice_periods": MAX_NOTICE_PERIODS,
            "working_days": WORKING_DAYS_OPTIONS,
            "work_shifts": WORK_SHIFT_OPTIONS,
        }

    @staticmethod
    def serialize_public_job_card(
        job: Job,
        is_saved: bool = False,
        has_applied: bool = False,
    ) -> dict:
        company = job.company
        client = job.client_company
        org_name = (company.name.strip() if company and company.name else "") or "Verified Employer"

        if job.hiring_account_type == "RECRUITMENT_AGENCY":
            if job.is_client_confidential or not client:
                hiring_display_name = f"Hiring through {org_name}"
                client_visible = False
            else:
                hiring_display_name = f"{client.client_name} (via {org_name})"
                client_visible = True
        else:
            hiring_display_name = org_name
            client_visible = True

        is_expired = bool(job.application_deadline and job.application_deadline < date.today())

        return {
            "id": job.id,
            "slug": job.slug,
            "job_title": job.job_title,
            "hiring_organisation_display": hiring_display_name,
            "hiring_account_type": job.hiring_account_type,
            "is_client_confidential": job.is_client_confidential,
            "client_name_visible": client_visible,
            "company_logo_url": company.logo_url if company else None,
            "company_verified": bool(company and company.verification_status in ("VERIFIED", "APPROVED")),
            "department": job.department,
            "workforce_track": job.workforce_track,
            "number_of_openings": job.number_of_openings,
            "employment_type": job.employment_type,
            "workplace_type": job.workplace_type,
            "job_location": job.job_location,
            "remote_location_restriction": job.remote_location_restriction,
            "experience_range": job.experience_range,
            "target_skills": job.target_skills or [],
            "educational_qualification": job.educational_qualification,
            "max_notice_period": job.max_notice_period,
            "salary_min_lpa": float(job.salary_min_lpa) if job.salary_min_lpa is not None else None,
            "salary_max_lpa": float(job.salary_max_lpa) if job.salary_max_lpa is not None else None,
            "working_days": job.working_days,
            "work_shift": job.work_shift,
            "benefits_and_perks": job.benefits_and_perks or [],
            "application_deadline": job.application_deadline,
            "is_accepting_applications": (job.status == "PUBLISHED" and not is_expired),
            "published_at": job.published_at,
            "is_saved": is_saved,
            "has_applied": has_applied,
        }

    @staticmethod
    def serialize_employer_job(job: Job) -> dict:
        base = JobService.serialize_public_job_card(job)
        base.update(
            {
                "status": job.status,
                "moderation_notes": job.moderation_notes,
                "client_company_id": job.client_company_id,
                "client_company_name": job.client_company.client_name if job.client_company else None,
                "job_description": job.job_description,
                "required_languages": job.required_languages or [],
                "industry_experience": job.industry_experience or [],
                "travel_required": job.travel_required,
                "views_count": job.views_count,
                "applications_count": job.applications_count,
                "created_at": job.created_at,
                "updated_at": job.updated_at,
            }
        )
        return base

    @staticmethod
    async def search_public_jobs_with_user_state(
        db: AsyncSession,
        optional_user: User | None = None,
        q: str | None = None,
        location: str | None = None,
        state: str | None = None,
        workplace_type: str | None = None,
        experience_range: str | None = None,
        department: str | None = None,
        employment_type: str | None = None,
        min_salary_lpa: float | None = None,
        sort_by: str = "relevance",
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        filter_fingerprint = hashlib.sha256(
            json.dumps(
                {
                    "q": (q or "").strip().lower(),
                    "location": (location or "").strip().lower(),
                    "state": (state or "").strip().lower(),
                    "workplace_type": workplace_type,
                    "experience_range": experience_range,
                    "department": department,
                    "employment_type": employment_type,
                    "min_salary_lpa": min_salary_lpa,
                    "sort_by": sort_by,
                    "limit": limit,
                    "offset": offset,
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()[:24]
        cache_key = f"public:jobs:search:{filter_fingerprint}"

        cached = await cache_get_json(cache_key)
        if cached is None:
            jobs, total = await JobRepository.search_public_published_jobs(
                db=db,
                q=q,
                location=location,
                state=state,
                workplace_type=workplace_type,
                experience_range=experience_range,
                department=department,
                employment_type=employment_type,
                min_salary_lpa=min_salary_lpa,
                sort_by=sort_by,
                limit=limit,
                offset=offset,
            )
            cached = {
                "total": total,
                "limit": limit,
                "offset": offset,
                "items": [JobService.serialize_public_job_card(j) for j in jobs],
            }
            await cache_set_json(cache_key, cached, ttl_seconds=45)

        items = [dict(item) for item in cached["items"]]
        if optional_user and items:
            profile = await CandidateRepository.get_profile_by_user_id(db, optional_user.id)
            if profile:
                job_ids = [UUID(str(item["id"])) for item in items]
                saved_ids, applied_ids = await JobRepository.get_candidate_job_flags(
                    db=db, candidate_profile_id=profile.id, job_ids=job_ids
                )
                saved_strs = {str(jid) for jid in saved_ids}
                applied_strs = {str(jid) for jid in applied_ids}
                for item in items:
                    jid_str = str(item["id"])
                    item["is_saved"] = jid_str in saved_strs
                    item["has_applied"] = jid_str in applied_strs

        return {
            "total": cached["total"],
            "limit": cached["limit"],
            "offset": cached["offset"],
            "items": items,
        }

    @staticmethod
    async def get_public_job_detail_hydrated(
        db: AsyncSession,
        job_id: UUID,
        optional_user: User | None = None,
    ) -> dict:
        job = await JobRepository.get_public_job_by_id(db, job_id)
        if not job:
            raise ResourceNotFoundError("This job isn't available anymore or may have closed.")

        buffered_views = 0
        try:
            r = get_redis()
            buffered_views = int(await r.incr(f"job:views:{job.id}"))
        except Exception:
            buffered_views = 0

        is_saved = False
        has_applied = False
        profile = None
        if optional_user:
            profile = await CandidateRepository.get_profile_by_user_id(db, optional_user.id)
            if profile:
                saved_ids, applied_ids = await JobRepository.get_candidate_job_flags(
                    db=db, candidate_profile_id=profile.id, job_ids=[job.id]
                )
                is_saved = job.id in saved_ids
                has_applied = job.id in applied_ids

        detail = JobService.serialize_public_job_card(
            job, is_saved=is_saved, has_applied=has_applied
        )
        detail.update(
            {
                "job_description": job.job_description,
                "required_languages": job.required_languages or [],
                "industry_experience": job.industry_experience or [],
                "travel_required": job.travel_required,
                "views_count": (job.views_count or 0) + buffered_views,
            }
        )

        if optional_user:
            if profile:
                detail["skill_gap"] = compute_skill_gap(profile, job)
                detail["guest_cta"] = None
            else:
                detail["skill_gap"] = {
                    "auth_required": False,
                    "summary_copy": "Complete your job seeker profile to see how your skills compare.",
                }
                detail["guest_cta"] = None
        else:
            detail["skill_gap"] = {
                "auth_required": True,
                "summary_copy": "Sign in as a job seeker to see which skills you already match and what to highlight.",
            }
            detail["guest_cta"] = {
                "login_to_apply": "/login?intent=apply",
                "login_for_skill_gap": "/login?intent=skill_gap",
            }

        return detail

    @staticmethod
    async def add_agency_client_company(
        db: AsyncSession,
        company_id: UUID,
        user: User,
        payload: ClientCompanyCreateRequest,
    ) -> dict:
        company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
        if not company:
            raise ResourceNotFoundError("We couldn't find your hiring workspace.")
        if company.account_type != "RECRUITMENT_AGENCY":
            raise Works24Exception(
                message="Client company management is available for Recruitment Agency accounts.",
                status_code=400,
                code="NOT_RECRUITMENT_AGENCY",
            )

        client = AgencyClientCompany(
            agency_company_id=company.id,
            client_name=payload.client_name.strip(),
            client_industry=payload.client_industry.strip() if payload.client_industry else None,
            client_city=payload.client_city.strip() if payload.client_city else None,
            client_website=payload.client_website.strip() if payload.client_website else None,
            created_by_user_id=user.id,
        )
        db.add(client)
        await db.flush()

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="AGENCY_CLIENT_COMPANY_ADDED",
            resource_type="AGENCY_CLIENT_COMPANY",
            resource_id=client.id,
        )
        await db.commit()
        return {
            "id": client.id,
            "client_name": client.client_name,
            "client_industry": client.client_industry,
            "client_city": client.client_city,
            "client_website": client.client_website,
        }

    @staticmethod
    async def save_job_draft(
        db: AsyncSession,
        company_id: UUID,
        user: User,
        payload: JobDraftRequest,
        job_id: UUID | None = None,
    ) -> dict:
        company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
        if not company:
            raise ResourceNotFoundError("We couldn't find your company workspace.")

        title_clean = (payload.job_title or "Untitled Draft Role").strip()
        if job_id:
            job = await JobRepository.get_employer_job(db, job_id, company.id)
            if not job:
                raise ResourceNotFoundError("We couldn't find that job draft.")
        else:
            job = Job(
                company_id=company.id,
                created_by_user_id=user.id,
                hiring_account_type=company.account_type,
                slug=_build_unique_slug(title_clean),
            )
            db.add(job)

        job.client_company_id = payload.client_company_id
        job.is_client_confidential = payload.is_client_confidential
        job.job_title = title_clean
        job.department = payload.department
        job.workforce_track = payload.workforce_track
        job.number_of_openings = payload.number_of_openings
        job.employment_type = payload.employment_type
        job.workplace_type = payload.workplace_type
        job.job_location = payload.job_location.strip() if payload.job_location else None
        job.remote_location_restriction = payload.remote_location_restriction
        job.application_deadline = payload.application_deadline
        job.job_description = payload.job_description
        job.experience_range = payload.experience_range
        job.target_skills = _normalize_skills_list(payload.target_skills)
        job.educational_qualification = payload.educational_qualification
        job.max_notice_period = payload.max_notice_period
        job.required_languages = payload.required_languages
        job.industry_experience = payload.industry_experience
        job.travel_required = payload.travel_required
        job.salary_min_lpa = payload.salary_min_lpa
        job.salary_max_lpa = payload.salary_max_lpa
        job.working_days = payload.working_days
        job.work_shift = payload.work_shift
        job.benefits_and_perks = payload.benefits_and_perks
        job.status = "DRAFT"

        await db.commit()
        await JobService._invalidate_job_caches(company.id)
        refreshed = await JobRepository.get_employer_job(db, job.id, company.id)
        return {
            "message": "Your job draft is saved—finish and publish whenever you're ready.",
            "job": JobService.serialize_employer_job(refreshed),
        }

    @staticmethod
    async def preview_job_listing(
        db: AsyncSession,
        company_id: UUID,
        payload: JobPublishRequest,
    ) -> dict:
        company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
        if not company:
            raise ResourceNotFoundError("We couldn't find your company workspace.")

        client = None
        if company.account_type == "RECRUITMENT_AGENCY":
            if not payload.client_company_id:
                raise Works24Exception(
                    message="Please choose or add a client company before previewing a client vacancy.",
                    status_code=400,
                    code="CLIENT_COMPANY_REQUIRED",
                )
            client = await JobRepository.get_active_agency_client(
                db=db, client_id=payload.client_company_id, agency_company_id=company.id
            )
            if not client:
                raise ResourceNotFoundError("We couldn't find that active client company in your agency registry.")

        temp_job = Job(
            id=uuid4(),
            slug="preview-job",
            company=company,
            client_company=client,
            hiring_account_type=company.account_type,
            is_client_confidential=payload.is_client_confidential,
            job_title=payload.job_title,
            department=payload.department,
            workforce_track=payload.workforce_track,
            number_of_openings=payload.number_of_openings,
            employment_type=payload.employment_type,
            workplace_type=payload.workplace_type,
            job_location=payload.job_location,
            remote_location_restriction=payload.remote_location_restriction,
            application_deadline=payload.application_deadline,
            job_description=payload.job_description,
            experience_range=payload.experience_range,
            target_skills=_normalize_skills_list(payload.target_skills),
            educational_qualification=payload.educational_qualification,
            max_notice_period=payload.max_notice_period,
            salary_min_lpa=payload.salary_min_lpa,
            salary_max_lpa=payload.salary_max_lpa,
            working_days=payload.working_days,
            work_shift=payload.work_shift,
            benefits_and_perks=payload.benefits_and_perks,
            status="PUBLISHED",
        )
        preview = JobService.serialize_public_job_card(temp_job)
        preview["job_description"] = payload.job_description
        return {"preview": preview}

    @staticmethod
    async def publish_job(
        db: AsyncSession,
        company_id: UUID,
        user: User,
        payload: JobPublishRequest,
        job_id: UUID | None = None,
    ) -> dict:
        # 1. Server-side entitlement gate (blocks NO_PLAN / TRIAL_EXPIRED with HTTP 402)
        await PlatformBillingService.assert_company_entitlement_active(
            db=db, company_id=company_id
        )

        company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
        if not company:
            raise ResourceNotFoundError("We couldn't find your company workspace.")

        if company.account_type == "RECRUITMENT_AGENCY":
            if not payload.client_company_id:
                raise Works24Exception(
                    message="Please choose or add a client company before submitting this vacancy.",
                    status_code=400,
                    code="CLIENT_COMPANY_REQUIRED",
                )
            client = await JobRepository.get_active_agency_client(
                db=db, client_id=payload.client_company_id, agency_company_id=company.id
            )
            if not client:
                raise ResourceNotFoundError("We couldn't find that active client company in your agency registry.")

        if job_id:
            job = await JobRepository.get_employer_job(db, job_id, company.id)
            if not job:
                raise ResourceNotFoundError("We couldn't find that job posting.")
        else:
            job = Job(
                company_id=company.id,
                created_by_user_id=user.id,
                hiring_account_type=company.account_type,
                slug=_build_unique_slug(payload.job_title),
            )
            db.add(job)

        job.client_company_id = payload.client_company_id if company.account_type == "RECRUITMENT_AGENCY" else None
        job.is_client_confidential = payload.is_client_confidential if company.account_type == "RECRUITMENT_AGENCY" else False
        job.job_title = payload.job_title.strip()
        job.department = payload.department
        job.workforce_track = payload.workforce_track
        job.number_of_openings = payload.number_of_openings
        job.employment_type = payload.employment_type
        job.workplace_type = payload.workplace_type
        job.job_location = payload.job_location.strip() if payload.job_location else None
        job.remote_location_restriction = payload.remote_location_restriction
        job.application_deadline = payload.application_deadline
        job.job_description = payload.job_description.strip()
        job.experience_range = payload.experience_range
        job.target_skills = _normalize_skills_list(payload.target_skills)
        job.educational_qualification = payload.educational_qualification
        job.max_notice_period = payload.max_notice_period
        job.required_languages = payload.required_languages
        job.industry_experience = payload.industry_experience
        job.travel_required = payload.travel_required
        job.salary_min_lpa = payload.salary_min_lpa
        job.salary_max_lpa = payload.salary_max_lpa
        job.working_days = payload.working_days
        job.work_shift = payload.work_shift
        job.benefits_and_perks = payload.benefits_and_perks

        job.status = "PENDING_REVIEW"
        job.moderation_notes = None

        # Flush to assign job.id before atomic credit deduction; if 402 is raised, transaction rolls back cleanly
        await db.flush()

        credit_res = await PlatformBillingService.consume_company_credit(
            db=db,
            company_id=company.id,
            actor_user_id=user.id,
            credit_type="JOB_CREDIT",
            amount=1,
            reason=f"Job Published: {job.job_title[:120]}",
            reference_id=f"JOB:{job.id}",
        )

        await NotificationService.emit(
            db,
            user_id=user.id,
            company_id=company.id,
            category="JOB",
            severity="INFO",
            title=f"Job Submitted for Review: {job.job_title}",
            message="Your job listing is in our moderation queue and will go live once approved.",
            action_url="/employer/jobs",
        )

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="JOB_SUBMITTED_FOR_REVIEW",
            resource_type="JOB",
            resource_id=job.id,
        )
        await db.commit()

        await cache_delete(f"billing:entitlement:{company.id}")
        await JobService._invalidate_job_caches(company.id)
        refreshed = await JobRepository.get_employer_job(db, job.id, company.id)
        return {
            "message": "Your job has been submitted for review and will go live once approved.",
            "job": JobService.serialize_employer_job(refreshed),
            "credit_deducted": credit_res.get("deducted", False),
            "job_credits_remaining": credit_res.get("balance_after"),
        }

    @staticmethod
    async def update_employer_job_lifecycle(
        db: AsyncSession,
        company_id: UUID,
        job_id: UUID,
        user: User,
        payload: JobLifecycleStatusRequest,
    ) -> dict:
        if payload.status == "PUBLISHED":
            await PlatformBillingService.assert_company_entitlement_active(
                db=db, company_id=company_id
            )

        job = await JobRepository.get_employer_job(db, job_id, company_id)
        if not job:
            raise ResourceNotFoundError("We couldn't find that job posting.")
        if job.status not in ("PUBLISHED", "PAUSED"):
            raise Works24Exception(
                message=f"You can only pause, resume, or close a job after it's published (current status: {job.status.replace('_', ' ').lower()}).",
                status_code=400,
                code="INVALID_JOB_STATUS_TRANSITION",
            )
        job.status = payload.status
        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action=f"JOB_SET_{payload.status}",
            resource_type="JOB",
            resource_id=job.id,
        )
        await db.commit()
        await JobService._invalidate_job_caches(company_id)
        return JobService.serialize_employer_job(job)

    @staticmethod
    async def get_ai_matched_jobs_for_candidate(
        db: AsyncSession,
        user: User,
        limit: int = 20,
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Please set up your job seeker profile to unlock AI-matched roles.")

        cache_key = f"candidate:ai_match:{profile.id}:{limit}"
        cached = await cache_get_json(cache_key)
        if cached is not None:
            return cached

        jobs, _ = await JobRepository.search_public_published_jobs(db=db, limit=100, offset=0)
        job_ids = [j.id for j in jobs]
        saved_ids, applied_ids = await JobRepository.get_candidate_job_flags(
            db=db, candidate_profile_id=profile.id, job_ids=job_ids
        )

        scored_items: list[dict] = []
        for job in jobs:
            fit = score_job_for_candidate(profile, job)
            card = JobService.serialize_public_job_card(
                job,
                is_saved=job.id in saved_ids,
                has_applied=job.id in applied_ids,
            )
            card["ai_match"] = fit
            scored_items.append(card)

        scored_items.sort(key=lambda item: item["ai_match"]["match_score"], reverse=True)
        payload = {
            "total_matched": len(scored_items[:limit]),
            "items": scored_items[:limit],
        }
        await cache_set_json(cache_key, payload, ttl_seconds=120)
        return payload

    @staticmethod
    async def get_or_update_job_alerts(
        db: AsyncSession,
        user: User,
        payload: JobAlertPreferenceRequest | None = None,
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Please set up your job seeker profile to manage job alerts.")

        stmt = select(CandidateJobAlertPreference).where(
            CandidateJobAlertPreference.candidate_profile_id == profile.id
        )
        pref = (await db.execute(stmt)).scalar_one_or_none()
        if not pref:
            pref = CandidateJobAlertPreference(
                candidate_profile_id=profile.id,
                is_enabled=True,
                frequency="DAILY",
            )
            db.add(pref)

        if payload is not None:
            pref.is_enabled = payload.is_enabled
            pref.frequency = payload.frequency
            await log_audit_event(
                db=db,
                actor_user_id=user.id,
                action="CANDIDATE_JOB_ALERTS_UPDATED",
                resource_type="CANDIDATE_PROFILE",
                resource_id=profile.id,
            )

        await db.commit()
        await db.refresh(pref)
        return {
            "is_enabled": pref.is_enabled,
            "frequency": pref.frequency,
            "last_sent_at": pref.last_sent_at,
        }