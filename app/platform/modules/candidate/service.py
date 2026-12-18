import asyncio
import logging
import re
from datetime import datetime, timezone
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.redis import cache_delete_pattern
from app.core.storage import (
    delete_candidate_photo,
    delete_resume_from_cloudinary,
    generate_signed_resume_url,
    upload_candidate_photo,
    upload_resume_to_cloudinary,
)
from app.platform.modules.candidate.completeness import calculate_profile_completeness
from app.platform.modules.candidate.constants import (
    AVAILABILITY_TYPES,
    CURRENT_EMPLOYMENT_STATUSES,
    EMPLOYMENT_TYPES,
    PREFERRED_INDUSTRY_OPTIONS,
    WORK_MODES,
    normalize_skill_name,
)
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.candidate.schemas import (
    CandidateProfileDownloadCvRequest,
    CandidateProfileDraftRequest,
    CandidateProfileSubmitRequest,
)
from app.platform.modules.candidate.tenure_engine import (
    calculate_merged_experience_months,
    format_tenure_label,
)
from app.platform.modules.cv_builder.pdf_renderer import render_ats_cv_pdf
from app.platform.modules.cv_builder.schemas import CvBuilderDocumentSchema
from app.shared.models.candidate import (
    CandidateCertification,
    CandidateEducation,
    CandidateExperience,
    CandidateProfile,
    CandidateProject,
    CandidateSkill,
)
from app.shared.models.user import User

logger = logging.getLogger(__name__)

_MONTH_ABBR = [
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


def _format_month_year(month: int | None, year: int | None) -> str | None:
    if not year:
        return None
    if month and 1 <= month <= 12:
        return f"{_MONTH_ABBR[month]} {year}"
    return str(year)


def _split_description_bullets(text: str | None) -> list[str]:
    if not text or not text.strip():
        return []
    bullets: list[str] = []
    for raw_line in text.splitlines():
        cleaned = re.sub(r"^[\s•\-\*–—]+", "", raw_line).strip()
        if cleaned:
            bullets.append(cleaned)
    return bullets


def _fire_and_forget_cloudinary_delete(public_id: str | None) -> None:
    if not public_id:
        return

    async def _run() -> None:
        try:
            await asyncio.to_thread(delete_resume_from_cloudinary, public_id)
        except Exception as exc:
            logger.warning(
                "Background Cloudinary CV cleanup failed for %s: %s",
                public_id,
                exc,
            )

    asyncio.create_task(_run())


def _fire_and_forget_photo_delete(public_id: str | None) -> None:
    if not public_id:
        return

    async def _run() -> None:
        try:
            await asyncio.to_thread(delete_candidate_photo, public_id)
        except Exception as exc:
            logger.warning(
                "Background Cloudinary photo cleanup failed for %s: %s",
                public_id,
                exc,
            )

    asyncio.create_task(_run())


class CandidateService:
    @staticmethod
    def get_form_options() -> dict:
        return {
            "experience_modes": ["FRESHER", "EXPERIENCED"],
            "current_employment_statuses": CURRENT_EMPLOYMENT_STATUSES,
            "employment_types": EMPLOYMENT_TYPES,
            "preferred_industries": PREFERRED_INDUSTRY_OPTIONS,
            "work_modes": WORK_MODES,
            "availability_types": AVAILABILITY_TYPES,
            "accepted_cv_formats": ["PDF", "DOCX"],
            "accepted_photo_formats": ["PNG", "JPG", "WEBP"],
        }

    @staticmethod
    def _serialize_candidate_self(profile: CandidateProfile, user: User) -> dict:
        completeness = calculate_profile_completeness(
            profile, user_is_verified=user.is_verified
        )
        sorted_exps = sorted(
            profile.experiences or [],
            key=lambda e: (
                1 if e.is_current else 0,
                e.start_year or 0,
                e.start_month or 0,
            ),
            reverse=True,
        )
        latest_exp = sorted_exps[0] if sorted_exps else None

        return {
            "id": profile.id,
            "user_id": user.id,
            "profile_status": profile.profile_status,
            "experience_mode": profile.experience_mode,
            "current_employment_status": profile.current_employment_status,
            "full_name": profile.full_name,
            "email": user.email,
            "phone": user.phone,
            "is_contact_verified": user.is_verified,
            "photo_url": getattr(profile, "photo_url", None),
            "current_city": profile.current_city,
            "headline": profile.headline,
            "about_me": profile.about_me,
            "date_of_birth": profile.date_of_birth,
            "date_of_birth_privacy": "PRIVATE_FROM_EMPLOYERS_BY_DEFAULT",
            "latest_job_title": latest_exp.job_title if latest_exp else None,
            "latest_employer": latest_exp.company_name if latest_exp else None,
            "total_experience_months": profile.total_experience_months,
            "total_experience_label": format_tenure_label(
                profile.total_experience_months
            ),
            "completeness_score": completeness["completeness_score"],
            "missing_items": completeness["missing_items"],
            "cv_quality_score": (
                float(profile.cv_quality_score)
                if profile.cv_quality_score is not None
                else None
            ),
            "cv_match_score": profile.cv_match_score,
            "cv": {
                "has_cv": bool(profile.cv_public_id),
                "filename": profile.cv_filename,
                "uploaded_at": profile.cv_uploaded_at,
            },
            "linkedin_url": profile.linkedin_url,
            "portfolio_github_url": profile.portfolio_github_url,
            "preferred_job_roles": profile.preferred_job_roles or [],
            "preferred_industries": profile.preferred_industries or [],
            "preferred_employment_types": profile.preferred_employment_types or [],
            "work_mode": profile.work_mode,
            "preferred_work_locations": profile.preferred_work_locations or [],
            "expected_annual_ctc_min": (
                float(profile.expected_annual_ctc_min)
                if profile.expected_annual_ctc_min is not None
                else None
            ),
            "expected_annual_ctc_max": (
                float(profile.expected_annual_ctc_max)
                if profile.expected_annual_ctc_max is not None
                else None
            ),
            "availability_type": profile.availability_type,
            "notice_period_days": profile.notice_period_days,
            "available_from_date": profile.available_from_date,
            "experiences": [
                {
                    "id": e.id,
                    "company_name": e.company_name,
                    "job_title": e.job_title,
                    "employment_type": e.employment_type,
                    "start_month": e.start_month,
                    "start_year": e.start_year,
                    "end_month": e.end_month,
                    "end_year": e.end_year,
                    "is_current": e.is_current,
                    "description": e.description,
                    "salary_label": (
                        "Current Compensation"
                        if e.is_current
                        else "Previous Compensation"
                    ),
                    "salary_amount": (
                        float(e.salary_amount)
                        if e.salary_amount is not None
                        else None
                    ),
                    "salary_frequency": e.salary_frequency,
                }
                for e in sorted_exps
            ],
            "projects": [
                {
                    "id": p.id,
                    "project_name": p.project_name,
                    "organisation_name": p.organisation_name,
                    "start_month": p.start_month,
                    "start_year": p.start_year,
                    "end_month": p.end_month,
                    "end_year": p.end_year,
                    "is_ongoing": p.is_ongoing,
                    "description": p.description,
                    "project_url": p.project_url,
                }
                for p in (profile.projects or [])
            ],
            "educations": [
                {
                    "id": ed.id,
                    "qualification": ed.qualification,
                    "institution": ed.institution,
                    "field_of_study": ed.field_of_study,
                    "graduation_year": ed.graduation_year,
                    "graduation_year_label": (
                        "Expected Graduation"
                        if ed.is_currently_studying
                        else "Graduated"
                    ),
                    "is_currently_studying": ed.is_currently_studying,
                }
                for ed in (profile.educations or [])
            ],
            "skills": [
                {
                    "id": s.id,
                    "raw_name": s.raw_name,
                    "canonical_name": s.canonical_name,
                    "is_pinned": s.is_pinned,
                }
                for s in (profile.skills or [])
            ],
            "certifications": [
                {
                    "id": c.id,
                    "certification_name": c.certification_name,
                    "issuing_organisation": c.issuing_organisation,
                    "issue_year": c.issue_year,
                    "credential_url": c.credential_url,
                }
                for c in (profile.certifications or [])
            ],
            "profile_updated_at": profile.profile_updated_at,
        }

    @staticmethod
    def _replace_child_collections(
        profile: CandidateProfile,
        experiences=None,
        projects=None,
        educations=None,
        skills=None,
        certifications=None,
    ) -> None:
        if experiences is not None:
            profile.experiences.clear()
            for item in experiences:
                profile.experiences.append(
                    CandidateExperience(
                        company_name=item.company_name.strip(),
                        job_title=item.job_title.strip(),
                        employment_type=item.employment_type,
                        start_month=item.start_month,
                        start_year=item.start_year,
                        end_month=item.end_month,
                        end_year=item.end_year,
                        is_current=item.is_current,
                        description=(
                            item.description.strip() if item.description else None
                        ),
                        salary_amount=item.salary_amount,
                        salary_frequency=item.salary_frequency,
                    )
                )

        if projects is not None:
            profile.projects.clear()
            for item in projects:
                profile.projects.append(
                    CandidateProject(
                        project_name=item.project_name.strip(),
                        organisation_name=(
                            item.organisation_name.strip()
                            if item.organisation_name
                            else None
                        ),
                        start_month=item.start_month,
                        start_year=item.start_year,
                        end_month=item.end_month,
                        end_year=item.end_year,
                        is_ongoing=item.is_ongoing,
                        description=(
                            item.description.strip() if item.description else None
                        ),
                        project_url=(
                            item.project_url.strip() if item.project_url else None
                        ),
                    )
                )

        if educations is not None:
            profile.educations.clear()
            for item in educations:
                profile.educations.append(
                    CandidateEducation(
                        qualification=item.qualification.strip(),
                        institution=item.institution.strip(),
                        field_of_study=(
                            item.field_of_study.strip()
                            if item.field_of_study
                            else None
                        ),
                        graduation_year=item.graduation_year,
                        is_currently_studying=item.is_currently_studying,
                    )
                )

        if skills is not None:
            profile.skills.clear()
            seen_canonical: set[str] = set()
            for item in skills:
                canonical = normalize_skill_name(item.name)
                if canonical and canonical.lower() not in seen_canonical:
                    seen_canonical.add(canonical.lower())
                    profile.skills.append(
                        CandidateSkill(
                            raw_name=item.name.strip(),
                            canonical_name=canonical,
                            is_pinned=item.is_pinned,
                        )
                    )

        if certifications is not None:
            profile.certifications.clear()
            for item in certifications:
                profile.certifications.append(
                    CandidateCertification(
                        certification_name=item.certification_name.strip(),
                        issuing_organisation=(
                            item.issuing_organisation.strip()
                            if item.issuing_organisation
                            else None
                        ),
                        issue_year=item.issue_year,
                        credential_url=(
                            item.credential_url.strip()
                            if item.credential_url
                            else None
                        ),
                    )
                )

    @staticmethod
    def _recalculate_metrics(profile: CandidateProfile, user: User) -> None:
        profile.total_experience_months = calculate_merged_experience_months(
            profile.experiences
        )
        comp = calculate_profile_completeness(
            profile, user_is_verified=user.is_verified
        )
        profile.completeness_score = comp["completeness_score"]
        profile.profile_updated_at = datetime.now(timezone.utc)

    @staticmethod
    async def get_my_profile(db: AsyncSession, user: User) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile yet."
            )
        return CandidateService._serialize_candidate_self(profile, user)

    @staticmethod
    async def save_draft(
        db: AsyncSession,
        user: User,
        payload: CandidateProfileDraftRequest,
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile yet."
            )

        data = payload.model_dump(exclude_unset=True)
        experiences = payload.experiences if "experiences" in data else None
        projects = payload.projects if "projects" in data else None
        educations = payload.educations if "educations" in data else None
        skills = payload.skills if "skills" in data else None
        certifications = (
            payload.certifications if "certifications" in data else None
        )

        for key in (
            "experiences",
            "projects",
            "educations",
            "skills",
            "certifications",
        ):
            data.pop(key, None)

        for field, value in data.items():
            setattr(profile, field, value)

        CandidateService._replace_child_collections(
            profile,
            experiences=experiences,
            projects=projects,
            educations=educations,
            skills=skills,
            certifications=certifications,
        )

        if profile.profile_status != "ACTIVE":
            profile.profile_status = "DRAFT"

        CandidateService._recalculate_metrics(profile, user)

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_PROFILE_DRAFT_SAVED",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()
        await cache_delete_pattern(f"admin:cv_gov:detail:{profile.id}")
        await cache_delete_pattern(f"admin:cand_gov:detail:{profile.id}")

        refreshed = await CandidateRepository.get_profile_by_user_id(db, user.id)
        return {
            "message": "Your draft is saved—pick up right where you left off whenever you're ready.",
            "profile": CandidateService._serialize_candidate_self(refreshed, user),
        }

    @staticmethod
    async def submit_profile(
        db: AsyncSession,
        user: User,
        payload: CandidateProfileSubmitRequest,
    ) -> dict:
        if not user.is_verified:
            raise Works24Exception(
                message="Please verify your email address first so recruiters can connect with you.",
                status_code=400,
                code="CONTACT_NOT_VERIFIED",
            )

        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile yet."
            )

        profile.experience_mode = payload.experience_mode
        profile.current_employment_status = payload.current_employment_status
        profile.full_name = payload.full_name.strip()
        profile.current_city = payload.current_city.strip()
        profile.headline = payload.headline.strip() if payload.headline else None
        profile.about_me = payload.about_me.strip() if payload.about_me else None
        profile.date_of_birth = payload.date_of_birth

        profile.preferred_job_roles = payload.preferred_job_roles
        profile.preferred_industries = payload.preferred_industries
        profile.preferred_employment_types = payload.preferred_employment_types
        profile.work_mode = payload.work_mode
        profile.preferred_work_locations = payload.preferred_work_locations
        profile.expected_annual_ctc_min = payload.expected_annual_ctc_min
        profile.expected_annual_ctc_max = payload.expected_annual_ctc_max
        profile.availability_type = payload.availability_type
        profile.notice_period_days = (
            payload.notice_period_days
            if payload.availability_type == "NOTICE_PERIOD"
            else None
        )
        profile.available_from_date = (
            payload.available_from_date
            if payload.availability_type == "SPECIFIC_DATE"
            else None
        )

        profile.linkedin_url = (
            payload.linkedin_url.strip() if payload.linkedin_url else None
        )
        profile.portfolio_github_url = (
            payload.portfolio_github_url.strip()
            if payload.portfolio_github_url
            else None
        )

        CandidateService._replace_child_collections(
            profile,
            experiences=payload.experiences,
            projects=payload.projects,
            educations=payload.educations,
            skills=payload.skills,
            certifications=payload.certifications,
        )

        if not profile.terms_accepted_at:
            profile.terms_accepted_at = datetime.now(timezone.utc)

        is_first_activation = profile.profile_status == "DRAFT"
        profile.profile_status = "ACTIVE"
        CandidateService._recalculate_metrics(profile, user)

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action=(
                "CANDIDATE_PROFILE_CREATED"
                if is_first_activation
                else "CANDIDATE_PROFILE_UPDATED"
            ),
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()
        await cache_delete_pattern(f"admin:cv_gov:detail:{profile.id}")
        await cache_delete_pattern(f"admin:cand_gov:detail:{profile.id}")
        await cache_delete_pattern(f"candidate:ai_match:{profile.id}:*")

        refreshed = await CandidateRepository.get_profile_by_user_id(db, user.id)
        return CandidateService._serialize_candidate_self(refreshed, user)

    @staticmethod
    async def download_profile_cv(
        db: AsyncSession,
        user: User,
        payload: CandidateProfileDownloadCvRequest | None = None,
    ) -> tuple[bytes, str]:
        """
        Generates a free ATS-friendly PDF CV from the candidate's live form state
        (or saved profile fallback) as soon as ANY single profile stage is filled.
        Strictly omits private fields (DOB, salary, CTC, notice period).
        """
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile yet."
            )

        fields_set = payload.model_fields_set if payload else set()

        def pick_str(field_name: str, fallback: str | None) -> str | None:
            if payload is not None and field_name in fields_set:
                val = getattr(payload, field_name)
                return val.strip() if isinstance(val, str) and val.strip() else None
            return (
                fallback.strip()
                if isinstance(fallback, str) and fallback.strip()
                else None
            )

        raw_full_name = pick_str("full_name", profile.full_name)
        current_city = pick_str("current_city", profile.current_city)
        headline = pick_str("headline", profile.headline)
        about_me = pick_str("about_me", profile.about_me)
        linkedin_url = pick_str("linkedin_url", profile.linkedin_url)
        portfolio_url = pick_str(
            "portfolio_github_url", profile.portfolio_github_url
        )

        # Experiences (sorted current first, then newest)
        if payload is not None and "experiences" in fields_set:
            src_exps = payload.experiences or []
        else:
            src_exps = profile.experiences or []

        sorted_exps = sorted(
            src_exps,
            key=lambda e: (
                1 if getattr(e, "is_current", False) else 0,
                getattr(e, "start_year", 0) or 0,
                getattr(e, "start_month", 0) or 0,
            ),
            reverse=True,
        )
        doc_experiences: list[dict] = []
        for e in sorted_exps:
            job_title = (getattr(e, "job_title", None) or "").strip() or None
            company = (getattr(e, "company_name", None) or "").strip() or None
            bullets = _split_description_bullets(getattr(e, "description", None))
            if not any([job_title, company, bullets]):
                continue
            is_current = bool(getattr(e, "is_current", False))
            doc_experiences.append(
                {
                    "job_title": job_title,
                    "company": company,
                    "location": None,
                    "start_date": _format_month_year(
                        getattr(e, "start_month", None),
                        getattr(e, "start_year", None),
                    ),
                    "end_date": (
                        None
                        if is_current
                        else _format_month_year(
                            getattr(e, "end_month", None),
                            getattr(e, "end_year", None),
                        )
                    ),
                    "is_current": is_current,
                    "bullets": bullets,
                }
            )

        # Projects
        if payload is not None and "projects" in fields_set:
            src_projects = payload.projects or []
        else:
            src_projects = profile.projects or []

        doc_projects: list[dict] = []
        for p in src_projects:
            name = (getattr(p, "project_name", None) or "").strip() or None
            org = (getattr(p, "organisation_name", None) or "").strip() or None
            url = (getattr(p, "project_url", None) or "").strip() or None
            bullets = _split_description_bullets(getattr(p, "description", None))
            if not any([name, org, url, bullets]):
                continue
            start_str = _format_month_year(
                getattr(p, "start_month", None),
                getattr(p, "start_year", None),
            )
            end_str = (
                "Present"
                if getattr(p, "is_ongoing", False)
                else _format_month_year(
                    getattr(p, "end_month", None),
                    getattr(p, "end_year", None),
                )
            )
            date_range = (
                " - ".join([d for d in [start_str, end_str] if d]) or None
            )
            doc_projects.append(
                {
                    "name": name,
                    "role_or_tech": org,
                    "date_range": date_range,
                    "url": url,
                    "bullets": bullets,
                }
            )

        # Educations
        if payload is not None and "educations" in fields_set:
            src_edus = payload.educations or []
        else:
            src_edus = profile.educations or []

        doc_educations: list[dict] = []
        for ed in src_edus:
            degree = (getattr(ed, "qualification", None) or "").strip() or None
            institution = (
                getattr(ed, "institution", None) or ""
            ).strip() or None
            field_of_study = (
                getattr(ed, "field_of_study", None) or ""
            ).strip() or None
            if not any([degree, institution, field_of_study]):
                continue
            grad_yr = getattr(ed, "graduation_year", None)
            is_studying = bool(getattr(ed, "is_currently_studying", False))
            grad_label = (
                f"Expected {grad_yr}"
                if (grad_yr and is_studying)
                else (str(grad_yr) if grad_yr else None)
            )
            doc_educations.append(
                {
                    "degree": degree,
                    "institution": institution,
                    "field_of_study": field_of_study,
                    "location": None,
                    "graduation_year": grad_label,
                    "grade": None,
                }
            )

        # Skills (pinned skills first, deduplicated)
        if payload is not None and "skills" in fields_set:
            src_skills = payload.skills or []
        else:
            src_skills = profile.skills or []

        sorted_skills = sorted(
            src_skills,
            key=lambda s: 0 if getattr(s, "is_pinned", False) else 1,
        )
        doc_skills: list[str] = []
        seen_skills: set[str] = set()
        for sk in sorted_skills:
            raw_sk = (
                getattr(sk, "canonical_name", None)
                or getattr(sk, "name", None)
                or ""
            ).strip()
            if not raw_sk:
                continue
            canonical = normalize_skill_name(raw_sk) or raw_sk
            if canonical.lower() not in seen_skills:
                seen_skills.add(canonical.lower())
                doc_skills.append(canonical)

        # Certifications
        if payload is not None and "certifications" in fields_set:
            src_certs = payload.certifications or []
        else:
            src_certs = profile.certifications or []

        doc_certs: list[dict] = []
        for c in src_certs:
            c_name = (
                getattr(c, "certification_name", None) or ""
            ).strip() or None
            issuer = (
                getattr(c, "issuing_organisation", None) or ""
            ).strip() or None
            year_val = getattr(c, "issue_year", None)
            cred_url = (
                getattr(c, "credential_url", None) or ""
            ).strip() or None
            if not any([c_name, issuer, cred_url]):
                continue
            doc_certs.append(
                {
                    "name": c_name,
                    "issuer": issuer,
                    "year": str(year_val) if year_val else None,
                    "credential_url": cred_url,
                }
            )

        has_any_stage = any(
            [
                raw_full_name,
                headline,
                about_me,
                doc_experiences,
                doc_projects,
                doc_educations,
                doc_skills,
                doc_certs,
            ]
        )
        if not has_any_stage:
            raise Works24Exception(
                message="Please complete at least one section of your profile (such as your name, experience, education, or skills) before downloading your CV.",
                status_code=400,
                code="PROFILE_EMPTY_FOR_CV",
            )

        display_name = (
            raw_full_name
            or (user.full_name.strip() if user.full_name else None)
            or "Works24 Candidate"
        )

        doc_model = CvBuilderDocumentSchema.model_validate(
            {
                "header": {
                    "full_name": display_name,
                    "headline": headline,
                    "location": current_city,
                    "phone": user.phone,
                    "email": user.email,
                    "linkedin_url": linkedin_url,
                    "portfolio_url": portfolio_url,
                },
                "summary": about_me,
                "experiences": doc_experiences,
                "educations": doc_educations,
                "skills": doc_skills,
                "projects": doc_projects,
                "certifications": doc_certs,
                "custom_sections": [],
            }
        )

        pdf_bytes, filename = render_ats_cv_pdf(doc_model)

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_PROFILE_CV_DOWNLOADED",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()

        return pdf_bytes, filename

    @staticmethod
    async def upload_or_replace_photo(
        db: AsyncSession, user: User, file: UploadFile
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile yet."
            )

        old_public_id = getattr(profile, "photo_public_id", None)
        uploaded = await upload_candidate_photo(
            file=file, candidate_id=str(profile.id)
        )

        profile.photo_public_id = uploaded.public_id
        profile.photo_url = uploaded.secure_url

        _fire_and_forget_photo_delete(old_public_id)

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_PHOTO_UPDATED",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()
        await cache_delete_pattern(f"admin:cand_gov:detail:{profile.id}")

        return {
            "photo_url": profile.photo_url,
            "message": "Your profile photo has been updated.",
        }

    @staticmethod
    async def remove_photo(db: AsyncSession, user: User) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile yet."
            )

        old_public_id = getattr(profile, "photo_public_id", None)
        if old_public_id:
            profile.photo_public_id = None
            profile.photo_url = None
            _fire_and_forget_photo_delete(old_public_id)

            await log_audit_event(
                db=db,
                actor_user_id=user.id,
                action="CANDIDATE_PHOTO_REMOVED",
                resource_type="CANDIDATE_PROFILE",
                resource_id=profile.id,
            )
            await db.commit()
            await cache_delete_pattern(f"admin:cand_gov:detail:{profile.id}")

        return {
            "photo_url": None,
            "message": "Your profile photo has been removed.",
        }

    @staticmethod
    async def upload_or_replace_cv(
        db: AsyncSession, user: User, file: UploadFile
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile yet."
            )

        old_public_id = profile.cv_public_id
        uploaded = await upload_resume_to_cloudinary(
            file=file, candidate_id=str(profile.id)
        )

        profile.cv_public_id = uploaded.public_id
        profile.cv_filename = uploaded.original_filename
        profile.cv_uploaded_at = datetime.now(timezone.utc)
        profile.cv_quality_score = None
        profile.cv_match_score = None

        _fire_and_forget_cloudinary_delete(old_public_id)
        CandidateService._recalculate_metrics(profile, user)

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_CV_UPLOADED",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()
        await cache_delete_pattern(f"admin:cv_gov:detail:{profile.id}")
        await cache_delete_pattern(f"admin:cand_gov:detail:{profile.id}")

        return {
            "filename": profile.cv_filename,
            "uploaded_at": profile.cv_uploaded_at,
            "completeness_score": profile.completeness_score,
            "message": "Your resume is uploaded. Run Works24 Pulse next to check your score and sync profile updates.",
        }

    @staticmethod
    async def get_cv_view_url(db: AsyncSession, user: User) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile or not profile.cv_public_id:
            raise ResourceNotFoundError("You haven't uploaded a resume yet.")

        file_ext = (
            (profile.cv_filename or "").rsplit(".", 1)[-1].lower()
            if profile.cv_filename
            else "pdf"
        )
        signed_url = generate_signed_resume_url(
            profile.cv_public_id,
            expires_in_seconds=900,
            file_ext=file_ext,
        )
        return {
            "filename": profile.cv_filename,
            "signed_url": signed_url,
            "expires_in_seconds": 900,
        }

    @staticmethod
    async def remove_cv(db: AsyncSession, user: User) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile yet."
            )

        if profile.cv_public_id:
            old_public_id = profile.cv_public_id
            profile.cv_public_id = None
            profile.cv_filename = None
            profile.cv_uploaded_at = None
            profile.cv_quality_score = None
            profile.cv_match_score = None

            _fire_and_forget_cloudinary_delete(old_public_id)
            CandidateService._recalculate_metrics(profile, user)

            await log_audit_event(
                db=db,
                actor_user_id=user.id,
                action="CANDIDATE_CV_REMOVED",
                resource_type="CANDIDATE_PROFILE",
                resource_id=profile.id,
            )
            await db.commit()
            await cache_delete_pattern(f"admin:cv_gov:detail:{profile.id}")
            await cache_delete_pattern(f"admin:cand_gov:detail:{profile.id}")

        return {
            "has_cv": False,
            "cv_quality_score": None,
            "cv_match_score": None,
            "completeness_score": profile.completeness_score,
            "message": "Your resume has been removed and its CV scores have been cleared.",
        }