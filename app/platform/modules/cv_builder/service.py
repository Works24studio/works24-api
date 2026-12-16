from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.audit import log_audit_event
from app.core.exceptions import Works24Exception
from app.platform.modules.cv_builder.pdf_renderer import render_ats_cv_pdf
from app.platform.modules.cv_builder.schemas import (
    CvBuilderDocumentSchema,
    CvBuilderDraftSaveResponse,
    CvBuilderStateResponse,
    CvCertificationItemSchema,
    CvEducationItemSchema,
    CvExperienceItemSchema,
    CvHeaderSchema,
    CvProjectItemSchema,
)
from app.shared.models.candidate import CandidateProfile
from app.shared.models.cv_builder import CandidateCvBuilderState
from app.shared.models.user import User

MONTH_NAMES = [
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def _fmt_month_year(month: int | None, year: int | None) -> str | None:
    if not year:
        return None
    if month and 1 <= month <= 12:
        return f"{MONTH_NAMES[month]} {year}"
    return str(year)


def _split_bullets(text: str | None) -> list[str]:
    if not text:
        return []
    lines = [ln.strip().lstrip("•-* ").strip() for ln in text.splitlines()]
    return [ln for ln in lines if ln][:10]


class CvBuilderService:
    @staticmethod
    async def _get_or_create_state(
        db: AsyncSession, user: User, for_update: bool = False
    ) -> CandidateCvBuilderState:
        stmt = select(CandidateCvBuilderState).where(
            CandidateCvBuilderState.user_id == user.id
        )
        if for_update:
            stmt = stmt.with_for_update()

        state = (await db.execute(stmt)).scalar_one_or_none()
        if state:
            return state

        profile_id = (
            await db.execute(
                select(CandidateProfile.id).where(CandidateProfile.user_id == user.id)
            )
        ).scalar_one_or_none()

        state = CandidateCvBuilderState(
            user_id=user.id,
            candidate_profile_id=profile_id,
            draft_json={},
            pdf_generations_used=0,
            max_free_generations=3,
        )
        db.add(state)
        await db.flush()
        return state

    @staticmethod
    async def get_state(db: AsyncSession, user: User) -> CvBuilderStateResponse:
        state = await CvBuilderService._get_or_create_state(db, user, for_update=False)
        draft = CvBuilderDocumentSchema.model_validate(state.draft_json or {})
        used = state.pdf_generations_used
        limit = state.max_free_generations
        remaining = max(0, limit - used)
        last_gen = state.last_generated_at
        await db.commit()

        return CvBuilderStateResponse(
            draft=draft,
            pdf_generations_used=used,
            max_free_generations=limit,
            remaining_generations=remaining,
            is_limit_reached=used >= limit,
            last_generated_at=last_gen,
        )

    @staticmethod
    async def save_draft(
        db: AsyncSession, user: User, payload: CvBuilderDocumentSchema
    ) -> CvBuilderDraftSaveResponse:
        state = await CvBuilderService._get_or_create_state(db, user, for_update=True)
        state.draft_json = payload.model_dump(mode="json")
        now_utc = datetime.now(timezone.utc)
        state.updated_at = now_utc
        await db.commit()

        return CvBuilderDraftSaveResponse(
            message="CV draft saved successfully.",
            updated_at=now_utc,
        )

    @staticmethod
    async def prefill_from_profile(
        db: AsyncSession, user: User
    ) -> CvBuilderDocumentSchema:
        stmt = (
            select(CandidateProfile)
            .where(CandidateProfile.user_id == user.id)
            .options(
                selectinload(CandidateProfile.experiences),
                selectinload(CandidateProfile.educations),
                selectinload(CandidateProfile.skills),
                selectinload(CandidateProfile.projects),
                selectinload(CandidateProfile.certifications),
            )
        )
        profile = (await db.execute(stmt)).scalar_one_or_none()
        if not profile:
            return CvBuilderDocumentSchema(
                header=CvHeaderSchema(
                    full_name=getattr(user, "full_name", None),
                    email=getattr(user, "email", None),
                    phone=getattr(user, "phone", None),
                )
            )

        return CvBuilderDocumentSchema(
            header=CvHeaderSchema(
                full_name=profile.full_name,
                headline=profile.headline,
                location=profile.current_city,
                phone=getattr(user, "phone", None),
                email=getattr(user, "email", None),
                linkedin_url=profile.linkedin_url,
                portfolio_url=profile.portfolio_github_url,
            ),
            summary=profile.about_me,
            experiences=[
                CvExperienceItemSchema(
                    job_title=exp.job_title,
                    company=exp.company_name,
                    start_date=_fmt_month_year(exp.start_month, exp.start_year),
                    end_date=_fmt_month_year(exp.end_month, exp.end_year),
                    is_current=exp.is_current,
                    bullets=_split_bullets(exp.description),
                )
                for exp in profile.experiences
            ],
            educations=[
                CvEducationItemSchema(
                    degree=edu.qualification,
                    institution=edu.institution,
                    field_of_study=edu.field_of_study,
                    graduation_year=str(edu.graduation_year) if edu.graduation_year else None,
                    grade=edu.grade_value,
                )
                for edu in profile.educations
            ],
            skills=[s.canonical_name for s in profile.skills],
            projects=[
                CvProjectItemSchema(
                    name=proj.project_name,
                    role_or_tech=proj.organisation_name,
                    date_range=" - ".join(
                        [
                            d
                            for d in [
                                _fmt_month_year(proj.start_month, proj.start_year),
                                "Present"
                                if proj.is_ongoing
                                else _fmt_month_year(proj.end_month, proj.end_year),
                            ]
                            if d
                        ]
                    )
                    or None,
                    url=proj.project_url,
                    bullets=_split_bullets(proj.description),
                )
                for proj in profile.projects
            ],
            certifications=[
                CvCertificationItemSchema(
                    name=cert.certification_name,
                    issuer=cert.issuing_organisation,
                    year=str(cert.issue_year) if cert.issue_year else None,
                    credential_url=cert.credential_url,
                )
                for cert in profile.certifications
            ],
            custom_sections=[],
        )

    @staticmethod
    async def generate_ats_pdf(
        db: AsyncSession, user: User, payload: CvBuilderDocumentSchema
    ) -> tuple[bytes, str, int, int, int]:
        state = await CvBuilderService._get_or_create_state(db, user, for_update=True)

        if state.pdf_generations_used >= state.max_free_generations:
            used = state.pdf_generations_used
            limit = state.max_free_generations
            await log_audit_event(
                db=db,
                actor_user_id=user.id,
                action="CV_BUILDER_BETA_LIMIT_HIT",
                resource_type="candidate_cv_builder_state",
                resource_id=str(state.id),
            )
            await db.commit()
            raise Works24Exception(
                message="Your 3 free beta CV PDF downloads are complete. Stick with Works24 — unlimited downloads and more ATS templates are coming soon!",
                status_code=403,
                code="CV_GENERATOR_BETA_LIMIT_REACHED",
                extra={"used": used, "limit": limit, "remaining": 0},
            )

        pdf_bytes, filename = render_ats_cv_pdf(payload)

        now_utc = datetime.now(timezone.utc)
        state.draft_json = payload.model_dump(mode="json")
        state.pdf_generations_used += 1
        state.last_generated_at = now_utc

        used = state.pdf_generations_used
        limit = state.max_free_generations
        remaining = max(0, limit - used)

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CV_BUILDER_PDF_GENERATED",
            resource_type="candidate_cv_builder_state",
            resource_id=str(state.id),
        )
        await db.commit()

        return pdf_bytes, filename, used, limit, remaining