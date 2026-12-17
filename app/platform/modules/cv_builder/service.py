import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.audit import log_audit_event
from app.core.email import send_email
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.platform.modules.coins.service import CoinsService
from app.platform.modules.cv_builder.pdf_renderer import render_ats_cv_pdf
from app.platform.modules.cv_builder.schemas import (
    CvBuilderDocumentSchema,
    CvCertificationItemSchema,
    CvEducationItemSchema,
    CvExperienceItemSchema,
    CvHeaderSchema,
    CvProjectItemSchema,
)
from app.platform.modules.cv_intelligence.quality_scorer import score_cv_quality
from app.shared.models.candidate import CandidateProfile
from app.shared.models.cv_analysis import CandidateCvAnalysis
from app.shared.models.cv_builder import (
    CandidateCoinTransaction,
    CvDocument,
    CvPersonProfile,
    CvPersonUnlock,
)
from app.shared.models.user import User

logger = logging.getLogger(__name__)

MONTH_NAMES = [
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def _clamp(value: str | None, max_len: int) -> str | None:
    if not value:
        return None
    cleaned = str(value).strip()
    return cleaned[:max_len] if cleaned else None


def _fmt_month_year(month: int | None, year: int | None) -> str | None:
    if not year:
        return None
    if month and 1 <= month <= 12:
        return f"{MONTH_NAMES[month]} {year}"
    return str(year)


def _split_bullets(text: str | None, limit: int = 10) -> list[str]:
    if not text:
        return []
    lines = [ln.strip().lstrip("•-* ").strip() for ln in text.splitlines()]
    return [ln for ln in lines if ln][:limit]


def _dispatch_email_non_blocking(to_email: str, subject: str, html_body: str) -> None:
    task = asyncio.create_task(
        send_email(to_email=to_email, subject=subject, html_body=html_body)
    )

    def _on_done(t: asyncio.Task) -> None:
        if not t.cancelled() and t.exception():
            logger.warning("CV Builder email failed for %s: %s", to_email, t.exception())

    task.add_done_callback(_on_done)


def _doc_to_parsed_cv_dict(doc: CvBuilderDocumentSchema) -> dict:
    """Converts a Design Your CV draft into the parser dict shape for live 100-pt scoring."""
    bullets: list[str] = []
    for exp in doc.experiences:
        bullets.extend(exp.bullets or [])
    for proj in doc.projects:
        bullets.extend(proj.bullets or [])

    text_parts = [
        doc.header.full_name or "",
        doc.header.headline or "",
        doc.summary or "",
        " ".join(doc.skills or []),
        " ".join(bullets),
    ]
    full_text = "\n".join(p for p in text_parts if p.strip())
    words = full_text.split()

    return {
        "is_readable": len(words) >= 15,
        "file_ext": "pdf",
        "byte_size": max(1024, len(full_text.encode("utf-8"))),
        "filename": f"{(doc.header.full_name or 'CV').replace(' ', '_')}_ATS_CV.pdf",
        "word_count": len(words),
        "page_count": 1,
        "table_count": 0,
        "ats_parse_rate": 95 if len(words) >= 30 else 60,
        "detected_name": doc.header.full_name,
        "emails": [doc.header.email] if doc.header.email else [],
        "phones": [doc.header.phone] if doc.header.phone else [],
        "linkedin_urls": [doc.header.linkedin_url] if doc.header.linkedin_url else [],
        "portfolio_urls": [doc.header.portfolio_url] if doc.header.portfolio_url else [],
        "links_trapped_in_header": False,
        "sections_present": {
            "summary": bool(doc.summary),
            "experience": len(doc.experiences) > 0,
            "internships_projects": len(doc.projects) > 0,
            "skills": len(doc.skills) > 0,
            "education": len(doc.educations) > 0,
            "certifications": len(doc.certifications) > 0,
        },
        "section_order": [
            k
            for k, present in (
                ("summary", bool(doc.summary)),
                ("experience", len(doc.experiences) > 0),
                ("internships_projects", len(doc.projects) > 0),
                ("skills", len(doc.skills) > 0),
                ("education", len(doc.educations) > 0),
            )
            if present
        ],
        "experiences": [
            {
                "company_name": e.company or "",
                "job_title": e.job_title or "",
                "start_year": 2024,
                "is_current": e.is_current,
            }
            for e in doc.experiences
        ],
        "educations": [
            {
                "qualification": ed.degree or "",
                "institution": ed.institution or "",
                "graduation_year": int(ed.graduation_year)
                if ed.graduation_year and ed.graduation_year.isdigit()
                else 2024,
            }
            for ed in doc.educations
        ],
        "bullet_lines": bullets,
        "bullet_count": len(bullets),
        "ideal_length_bullet_count": sum(1 for b in bullets if 8 <= len(b.split()) <= 28),
        "action_verb_bullet_count": sum(1 for b in bullets if len(b.split()) >= 5),
        "weak_bullets": [b for b in bullets if len(b.split()) < 7][:6],
        "repeated_starters": {},
        "typos_found": [],
        "quantified_metrics": [b for b in bullets if any(ch.isdigit() for ch in b)][:15],
        "quantified_metric_count": sum(1 for b in bullets if any(ch.isdigit() for ch in b)),
        "date_ranges": [
            f"{e.start_date} - {'Present' if e.is_current else (e.end_date or '')}"
            for e in doc.experiences
            if e.start_date
        ],
        "month_year_date_count": sum(1 for e in doc.experiences if e.start_date),
        "numeric_date_count": 0,
        "year_only_range_count": 0,
        "detected_soft_skills": [],
        "leadership_hits": [],
        "bias_triggers": [],
        "extracted_skills": doc.skills or [],
        "raw_text_preview": full_text[:1800],
    }


class CvBuilderService:
    @staticmethod
    async def get_or_create_self_profile(db: AsyncSession, user: User) -> CvPersonProfile:
        stmt = select(CvPersonProfile).where(
            CvPersonProfile.owner_user_id == user.id,
            CvPersonProfile.profile_scope == "SELF",
        )
        profile = (await db.execute(stmt)).scalar_one_or_none()
        if profile:
            return profile

        profile = CvPersonProfile(
            owner_user_id=user.id,
            profile_scope="SELF",
            display_name="My CV",
            permission_confirmed=True,
            is_unlocked=True,
        )
        db.add(profile)
        await db.flush()
        return profile

    @staticmethod
    async def get_workspace(db: AsyncSession, user: User) -> dict:
        await CvBuilderService.get_or_create_self_profile(db, user)
        wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=False)

        profiles = (
            await db.execute(
                select(CvPersonProfile)
                .options(selectinload(CvPersonProfile.documents))
                .where(CvPersonProfile.owner_user_id == user.id)
                .order_by(CvPersonProfile.profile_scope.desc(), CvPersonProfile.created_at.desc())
            )
        ).scalars().all()

        coin_balance = wallet.balance
        payload_profiles = [
            {
                "id": str(p.id),
                "profile_scope": p.profile_scope,
                "display_name": p.display_name,
                "permission_confirmed": p.permission_confirmed,
                "is_unlocked": p.profile_scope == "SELF" or p.is_unlocked,
                "unlocked_at": p.unlocked_at,
                "documents": [
                    {
                        "id": str(d.id),
                        "title": d.title,
                        "source_type": d.source_type,
                        "template_key": d.template_key,
                        "last_quality_score_100": d.last_quality_score_100,
                        "is_private": d.is_private,
                        "last_exported_at": d.last_exported_at,
                        "updated_at": d.updated_at,
                    }
                    for d in p.documents
                ],
            }
            for p in profiles
        ]
        await db.commit()
        return {"coin_balance": coin_balance, "profiles": payload_profiles}

    @staticmethod
    async def create_other_person_profile(
        db: AsyncSession, user: User, display_name: str, permission_confirmed: bool
    ) -> dict:
        if not permission_confirmed:
            raise Works24Exception(
                message="Please confirm that you have permission to use this person's details.",
                status_code=400,
                code="PERMISSION_REQUIRED",
            )
        person = CvPersonProfile(
            owner_user_id=user.id,
            profile_scope="OTHER_PERSON",
            display_name=display_name.strip()[:160],
            permission_confirmed=True,
            is_unlocked=False,
        )
        db.add(person)
        await db.commit()
        return {
            "id": str(person.id),
            "profile_scope": person.profile_scope,
            "display_name": person.display_name,
            "is_unlocked": person.is_unlocked,
        }

    @staticmethod
    async def create_or_duplicate_document(
        db: AsyncSession,
        user: User,
        person_profile_id: UUID,
        title: str,
        template_key: str = "ats_classic",
        source_document_id: UUID | None = None,
    ) -> dict:
        person = (
            await db.execute(
                select(CvPersonProfile).where(
                    CvPersonProfile.id == person_profile_id,
                    CvPersonProfile.owner_user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if not person:
            raise ResourceNotFoundError("CV profile not found.")

        initial_json: dict = {}
        if source_document_id:
            src_doc = (
                await db.execute(
                    select(CvDocument).where(
                        CvDocument.id == source_document_id,
                        CvDocument.owner_user_id == user.id,
                    )
                )
            ).scalar_one_or_none()
            if src_doc:
                initial_json = dict(src_doc.document_json or {})

        doc = CvDocument(
            person_profile_id=person.id,
            owner_user_id=user.id,
            title=title.strip()[:160] or "Untitled CV",
            source_type="MANUAL",
            template_key=template_key or "ats_classic",
            document_json=initial_json,
            is_private=(person.profile_scope == "OTHER_PERSON"),
        )
        db.add(doc)
        await db.commit()
        return {
            "id": str(doc.id),
            "person_profile_id": str(person.id),
            "title": doc.title,
            "template_key": doc.template_key,
            "document": CvBuilderDocumentSchema.model_validate(doc.document_json or {}),
        }

    @staticmethod
    async def delete_document(db: AsyncSession, user: User, doc_id: UUID) -> dict:
        doc = (
            await db.execute(
                select(CvDocument).where(
                    CvDocument.id == doc_id,
                    CvDocument.owner_user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if not doc:
            raise ResourceNotFoundError("CV document not found.")

        await db.delete(doc)
        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action=f"CV_DOCUMENT_DELETED:{doc_id}",
            resource_type="CV_DOCUMENT",
            resource_id=str(doc_id),
        )
        await db.commit()
        return {"deleted": True, "id": str(doc_id)}

    @staticmethod
    async def prefill_from_profile(db: AsyncSession, user: User) -> CvBuilderDocumentSchema:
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
                    full_name=_clamp(getattr(user, "full_name", None), 120),
                    email=_clamp(getattr(user, "email", None), 150),
                    phone=_clamp(getattr(user, "phone", None), 40),
                )
            )

        return CvBuilderDocumentSchema(
            header=CvHeaderSchema(
                full_name=_clamp(profile.full_name, 120),
                headline=_clamp(profile.headline, 180),
                location=_clamp(profile.current_city, 120),
                phone=_clamp(getattr(user, "phone", None), 40),
                email=_clamp(getattr(user, "email", None), 150),
                linkedin_url=_clamp(profile.linkedin_url, 300),
                portfolio_url=_clamp(profile.portfolio_github_url, 300),
            ),
            summary=_clamp(profile.about_me, 2000),
            experiences=[
                CvExperienceItemSchema(
                    job_title=_clamp(exp.job_title, 150),
                    company=_clamp(exp.company_name, 150),
                    start_date=_clamp(_fmt_month_year(exp.start_month, exp.start_year), 40),
                    end_date=_clamp(_fmt_month_year(exp.end_month, exp.end_year), 40),
                    is_current=exp.is_current,
                    bullets=_split_bullets(exp.description, limit=15),
                )
                for exp in (profile.experiences or [])[:20]
            ],
            educations=[
                CvEducationItemSchema(
                    degree=_clamp(edu.qualification, 150),
                    institution=_clamp(edu.institution, 200),
                    field_of_study=_clamp(edu.field_of_study, 150),
                    graduation_year=_clamp(
                        str(edu.graduation_year) if edu.graduation_year else None, 30
                    ),
                    grade=_clamp(edu.grade_value, 40),
                )
                for edu in (profile.educations or [])[:10]
            ],
            skills=[s.canonical_name for s in (profile.skills or [])[:80] if s.canonical_name],
            projects=[
                CvProjectItemSchema(
                    name=_clamp(proj.project_name, 150),
                    role_or_tech=_clamp(proj.organisation_name, 180),
                    date_range=_clamp(
                        " - ".join(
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
                        60,
                    ),
                    url=_clamp(proj.project_url, 300),
                    bullets=_split_bullets(proj.description, limit=10),
                )
                for proj in (profile.projects or [])[:15]
            ],
            certifications=[
                CvCertificationItemSchema(
                    name=_clamp(cert.certification_name, 180),
                    issuer=_clamp(cert.issuing_organisation, 180),
                    year=_clamp(str(cert.issue_year) if cert.issue_year else None, 30),
                    credential_url=_clamp(cert.credential_url, 300),
                )
                for cert in (profile.certifications or [])[:15]
            ],
            custom_sections=[],
        )

    @staticmethod
    async def check_draft_quality(
        db: AsyncSession,
        user: User,
        doc_id: UUID,
        payload: CvBuilderDocumentSchema,
    ) -> dict:
        doc = (
            await db.execute(
                select(CvDocument).where(
                    CvDocument.id == doc_id,
                    CvDocument.owner_user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if not doc:
            raise ResourceNotFoundError("CV document not found.")

        parsed_draft = _doc_to_parsed_cv_dict(payload)
        report = score_cv_quality(parsed_cv=parsed_draft)

        doc.document_json = payload.model_dump(mode="json")
        doc.last_quality_score_100 = report.get("overall_score_100", 0)
        doc.last_quality_report_json = report
        await db.commit()
        return report

    @staticmethod
    async def compare_with_existing_cv(
        db: AsyncSession, user: User, doc_id: UUID
    ) -> dict:
        doc = (
            await db.execute(
                select(CvDocument).where(
                    CvDocument.id == doc_id,
                    CvDocument.owner_user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if not doc:
            raise ResourceNotFoundError("CV document not found.")

        new_schema = CvBuilderDocumentSchema.model_validate(doc.document_json or {})
        new_report = score_cv_quality(parsed_cv=_doc_to_parsed_cv_dict(new_schema))
        new_score = int(new_report.get("overall_score_100", 0))

        profile = (
            await db.execute(
                select(CandidateProfile).where(CandidateProfile.user_id == user.id)
            )
        ).scalar_one_or_none()

        old_score = None
        old_skills: set[str] = set()
        if profile:
            analysis = (
                await db.execute(
                    select(CandidateCvAnalysis).where(
                        CandidateCvAnalysis.candidate_profile_id == profile.id
                    )
                )
            ).scalar_one_or_none()
            if analysis and analysis.quality_report_json:
                old_score = int(analysis.quality_report_json.get("overall_score_100", 0))
                old_skills = {
                    s.lower()
                    for s in (analysis.parsed_cv_json or {}).get("extracted_skills", [])
                }

        new_skills = {s.lower() for s in (new_schema.skills or [])}
        return {
            "existing_score_100": old_score,
            "new_score_100": new_score,
            "score_delta": (new_score - old_score) if old_score is not None else None,
            "skills_added": sorted(new_skills - old_skills),
            "skills_removed": sorted(old_skills - new_skills),
            "new_report": new_report,
        }

    @staticmethod
    async def export_pdf_with_coin_gate(
        db: AsyncSession,
        user: User,
        doc_id: UUID,
        payload: CvBuilderDocumentSchema,
    ) -> tuple[bytes, str, int, bool]:
        """
        Generates the PDF BEFORE charging.
        - SELF CVs are free and unlimited.
        - OTHER_PERSON CVs cost 1 Works24 Coin on first download only.
        - Debit + unlock happen in one atomic DB transaction after PDF bytes are ready.
        """
        doc = (
            await db.execute(
                select(CvDocument)
                .options(selectinload(CvDocument.person_profile))
                .where(
                    CvDocument.id == doc_id,
                    CvDocument.owner_user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if not doc:
            raise ResourceNotFoundError("CV document not found.")

        person = doc.person_profile
        is_free = person.profile_scope == "SELF" or person.is_unlocked

        # 1. Generate PDF bytes FIRST so failed exports cost 0 coins
        pdf_bytes, filename = render_ats_cv_pdf(payload)

        now_utc = datetime.now(timezone.utc)
        doc.document_json = payload.model_dump(mode="json")
        doc.last_exported_at = now_utc

        if is_free:
            wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=False)
            balance_after = wallet.balance
            await db.commit()
            return pdf_bytes, filename, balance_after, False

        # 2. Atomic unlock + debit for OTHER_PERSON (row-locked)
        person_locked = (
            await db.execute(
                select(CvPersonProfile)
                .where(CvPersonProfile.id == person.id)
                .with_for_update()
            )
        ).scalar_one()

        if person_locked.is_unlocked:
            wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=False)
            balance_after = wallet.balance
            await db.commit()
            return pdf_bytes, filename, balance_after, False

        wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=True)
        if wallet.balance < 1:
            raise Works24Exception(
                message="You need 1 Works24 Coin to unlock and download this person's CV profile.",
                status_code=402,
                code="INSUFFICIENT_COINS",
                extra={"balance": wallet.balance, "required": 1, "document_id": str(doc.id)},
            )

        wallet.balance -= 1
        balance_after = wallet.balance

        tx = CandidateCoinTransaction(
            user_id=user.id,
            tx_type="DEBIT_UNLOCK",
            coins_delta=-1,
            balance_after=balance_after,
            person_profile_id=person_locked.id,
            idempotency_key=f"UNLOCK:{user.id}:{person_locked.id}",
            description=f"Unlocked CV profile: {person_locked.display_name}",
        )
        db.add(tx)
        await db.flush()

        db.add(
            CvPersonUnlock(
                buyer_user_id=user.id,
                person_profile_id=person_locked.id,
                coin_tx_id=tx.id,
            )
        )
        person_locked.is_unlocked = True
        person_locked.unlocked_at = now_utc

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action=f"CV_PERSON_PROFILE_UNLOCKED:{person_locked.id}",
            resource_type="CV_PERSON_PROFILE",
            resource_id=str(person_locked.id),
        )
        await db.commit()

        if user.email:
            _dispatch_email_non_blocking(
                to_email=user.email,
                subject=f"CV Profile Unlocked — {person_locked.display_name}",
                html_body=(
                    f"<p>Hi {getattr(user, 'full_name', None) or 'there'},</p>"
                    f"<p>You used <strong>1 Works24 Coin</strong> to unlock "
                    f"<strong>{person_locked.display_name}</strong>'s CV profile.</p>"
                    f"<p><strong>Remaining Balance:</strong> {balance_after} Coin(s)</p>"
                    "<p>Future edits, role-specific versions, and PDF downloads for "
                    "this person are now free.</p>"
                ),
            )

        return pdf_bytes, filename, balance_after, True