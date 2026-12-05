from datetime import datetime, timezone
from uuid import UUID
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.storage import generate_signed_cv_url
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.candidate.service import CandidateService
from app.platform.modules.cv_intelligence.parser import (
    _enrich_with_openai_if_available,
    compute_bytes_sha256,
    extract_and_parse_cv,
)
from app.platform.modules.cv_intelligence.quality_scorer import score_cv_quality
from app.platform.modules.cv_intelligence.report_generator import build_pulse_audit_pdf
from app.platform.modules.cv_intelligence.schemas import CvSyncApplyRequest
from app.platform.modules.cv_intelligence.sync_engine import compute_cv_profile_sync
from app.shared.intelligence.normalizers import normalize_skill_tag
from app.shared.models.candidate import CandidateEducation, CandidateExperience, CandidateSkill
from app.shared.models.cv_analysis import CandidateCvAnalysis
from app.shared.models.job import Job
from app.shared.models.user import User


class CvQualityService:
    @staticmethod
    async def _build_tailoring_contexts(
        db: AsyncSession,
        profile,
        job_id: UUID | None = None,
    ) -> tuple[dict, dict, str | None]:
        profile_ctx = {
            "total_experience_months": profile.total_experience_months,
            "preferred_job_roles": profile.preferred_job_roles or [],
            "linkedin_url": profile.linkedin_url,
            "target_skills": [s.canonical_name for s in (profile.skills or [])],
        }
        job_ctx: dict = {}
        tailored_title: str | None = None

        if job_id:
            job = (
                await db.execute(select(Job).where(Job.id == job_id))
            ).scalar_one_or_none()
            if job:
                tailored_title = job.job_title
                job_ctx = {
                    "title": job.job_title,
                    "target_skills": job.target_skills or [],
                    "experience_band": getattr(job, "experience_range", None),
                }
        return profile_ctx, job_ctx, tailored_title

    @staticmethod
    async def evaluate_cv_quality(
        db: AsyncSession,
        user: User,
        force_reparse: bool = False,
        job_id: UUID | None = None,
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("We couldn't find your candidate profile. Please complete basic setup first.")

        if not profile.cv_public_id:
            raise Works24Exception(
                message="Please upload your resume (PDF or DOCX) first to launch Works24 Pulse.",
                status_code=400,
                code="CV_NOT_UPLOADED",
            )

        profile_ctx, job_ctx, tailored_title = await CvQualityService._build_tailoring_contexts(
            db, profile, job_id
        )

        stmt = select(CandidateCvAnalysis).where(
            CandidateCvAnalysis.candidate_profile_id == profile.id
        )
        analysis = (await db.execute(stmt)).scalar_one_or_none()

        # Fast-path: reuse cached parsed JSON if same CV asset & not force_reparse
        if (
            analysis
            and not force_reparse
            and analysis.cv_public_id == profile.cv_public_id
            and analysis.parsed_cv_json
            and "ats_parse_rate" in analysis.parsed_cv_json
        ):
            report = score_cv_quality(
                parsed_cv=analysis.parsed_cv_json,
                experience_mode=profile.experience_mode,
                profile_context=profile_ctx,
                target_job_context=job_ctx,
            )
            cv_filename = profile.cv_filename
            cv_sha256 = analysis.cv_sha256
            now_utc = datetime.now(timezone.utc)

            profile.cv_quality_score = report["total_score"]
            analysis.quality_score = report["total_score"]
            analysis.quality_report_json = report
            analysis.analyzed_at = now_utc
            await db.commit()

            return {
                "has_cv": True,
                "cv_filename": cv_filename,
                "cv_sha256": cv_sha256,
                "cached_hit": True,
                "quality_score": report["total_score"],
                "overall_score_100": report["overall_score_100"],
                "display_score": report.get("display_score"),
                "max_score": 10.0,
                "ats_parse_rate": report.get("ats_parse_rate", 0),
                "detected_persona": report.get("detected_persona", "MID_LEVEL_IC"),
                "peer_benchmark": report.get("peer_benchmark"),
                "tailored_for_job_title": tailored_title,
                "is_readable": report.get("is_readable", True),
                "headline_feedback": report["headline_feedback"],
                "breakdown": report["breakdown"],
                "pillars": report.get("pillars", []),
                "bullet_rewrites": report.get("bullet_rewrites", []),
                "improvement_tips": report["improvement_tips"],
                "strengths": report["strengths"],
                "analyzed_at": now_utc,
            }

        file_ext = (profile.cv_filename or "").rsplit(".", 1)[-1].lower() if profile.cv_filename else "pdf"
        cv_filename = profile.cv_filename

        signed_url = generate_signed_cv_url(
            profile.cv_public_id,
            expires_in_seconds=300,
            file_ext=file_ext,
        )
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(signed_url)
            if resp.status_code != 200:
                raise Works24Exception(
                    message="We couldn't retrieve your resume file from storage right now. Please try again.",
                    status_code=502,
                    code="CV_STORAGE_FETCH_FAILED",
                )
            cv_bytes = resp.content

        sha256_hash = compute_bytes_sha256(cv_bytes)
        parsed_cv = extract_and_parse_cv(cv_bytes, file_ext=file_ext, filename=cv_filename)
        if parsed_cv.get("is_readable"):
            parsed_cv = await _enrich_with_openai_if_available(
                parsed_cv.get("raw_text_preview", ""), parsed_cv
            )

        report = score_cv_quality(
            parsed_cv=parsed_cv,
            experience_mode=profile.experience_mode,
            profile_context=profile_ctx,
            target_job_context=job_ctx,
        )
        now_utc = datetime.now(timezone.utc)

        if not analysis:
            analysis = CandidateCvAnalysis(
                candidate_profile_id=profile.id,
                cv_public_id=profile.cv_public_id,
                cv_sha256=sha256_hash,
                file_ext=file_ext,
                is_readable=parsed_cv.get("is_readable", True),
                raw_text_preview=parsed_cv.get("raw_text_preview"),
                parsed_cv_json=parsed_cv,
                quality_score=report["total_score"],
                quality_report_json=report,
                analyzed_at=now_utc,
            )
            db.add(analysis)
        else:
            analysis.cv_public_id = profile.cv_public_id
            analysis.cv_sha256 = sha256_hash
            analysis.file_ext = file_ext
            analysis.is_readable = parsed_cv.get("is_readable", True)
            analysis.raw_text_preview = parsed_cv.get("raw_text_preview")
            analysis.parsed_cv_json = parsed_cv
            analysis.quality_score = report["total_score"]
            analysis.quality_report_json = report
            analysis.analyzed_at = now_utc

        profile.cv_quality_score = report["total_score"]

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_CV_QUALITY_SCORED",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()

        return {
            "has_cv": True,
            "cv_filename": cv_filename,
            "cv_sha256": sha256_hash,
            "cached_hit": False,
            "quality_score": report["total_score"],
            "overall_score_100": report["overall_score_100"],
            "display_score": report.get("display_score"),
            "max_score": 10.0,
            "ats_parse_rate": report.get("ats_parse_rate", 0),
            "detected_persona": report.get("detected_persona", "MID_LEVEL_IC"),
            "peer_benchmark": report.get("peer_benchmark"),
            "tailored_for_job_title": tailored_title,
            "is_readable": report.get("is_readable", True),
            "headline_feedback": report["headline_feedback"],
            "breakdown": report["breakdown"],
            "pillars": report.get("pillars", []),
            "bullet_rewrites": report.get("bullet_rewrites", []),
            "improvement_tips": report["improvement_tips"],
            "strengths": report["strengths"],
            "analyzed_at": now_utc,
        }

    @staticmethod
    async def generate_downloadable_report(
        db: AsyncSession,
        user: User,
        job_id: UUID | None = None,
    ) -> tuple[bytes, str, dict]:
        quality_res = await CvQualityService.evaluate_cv_quality(
            db=db, user=user, force_reparse=False, job_id=job_id
        )
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        stmt = select(CandidateCvAnalysis).where(CandidateCvAnalysis.candidate_profile_id == profile.id)
        analysis = (await db.execute(stmt)).scalar_one()

        sync_report = compute_cv_profile_sync(
            profile=profile,
            user=user,
            parsed_cv=analysis.parsed_cv_json,
        )
        pdf_bytes = build_pulse_audit_pdf(
            candidate_name=profile.full_name or "Candidate",
            cv_filename=profile.cv_filename or "Resume.pdf",
            quality_report=quality_res,
            sync_report=sync_report,
        )
        safe_name = "".join(c if c.isalnum() else "_" for c in (profile.full_name or "Candidate")).strip("_")
        download_filename = f"Works24_Pulse_Report_{safe_name or 'Candidate'}.pdf"
        return pdf_bytes, download_filename, {"quality": quality_res, "sync": sync_report}


class CvSyncService:
    @staticmethod
    async def get_sync_comparison(db: AsyncSession, user: User) -> dict:
        quality_res = await CvQualityService.evaluate_cv_quality(db=db, user=user, force_reparse=False)

        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")
        
        cv_filename = profile.cv_filename
        stmt = select(CandidateCvAnalysis).where(CandidateCvAnalysis.candidate_profile_id == profile.id)
        analysis = (await db.execute(stmt)).scalar_one()
        if not analysis or not analysis.parsed_cv_json:
            raise Works24Exception(
            message="Resume analysis data is not available yet. Please run Works24 Pulse first.",
            status_code=400,
            code="CV_ANALYSIS_MISSING",
         )
        parsed_cv_snapshot = analysis.parsed_cv_json
        sync_report = compute_cv_profile_sync(
            profile=profile,
            user=user,
            parsed_cv=parsed_cv_snapshot,
        )
        match_pct = sync_report.get("match_percentage")
        analysis.sync_report_json = sync_report
        profile.cv_match_score = match_pct
        await db.commit()

        return {
            "cv_filename": cv_filename,
            "quality_summary": {
                "quality_score": quality_res["quality_score"],
                "overall_score_100": quality_res["overall_score_100"],
                "display_score": quality_res["display_score"],
                "headline_feedback": quality_res["headline_feedback"],
            },
            "sync_report": sync_report,
        }

    @staticmethod
    async def apply_sync_changes(
        db: AsyncSession,
        user: User,
        payload: CvSyncApplyRequest,
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile or not profile.cv_public_id:
            raise Works24Exception(
                message="Please upload your resume before applying CV sync updates.",
                status_code=400,
                code="CV_NOT_UPLOADED",
            )

        stmt = select(CandidateCvAnalysis).where(CandidateCvAnalysis.candidate_profile_id == profile.id)
        analysis = (await db.execute(stmt)).scalar_one_or_none()
        if not analysis or not analysis.parsed_cv_json:
            await CvQualityService.evaluate_cv_quality(db=db, user=user)
            profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
            analysis = (await db.execute(stmt)).scalar_one()

        sync_report = compute_cv_profile_sync(profile=profile, user=user, parsed_cv=analysis.parsed_cv_json)
        parsed_cv = analysis.parsed_cv_json
        cv_exps = parsed_cv.get("experiences", [])
        cv_edus = parsed_cv.get("educations", [])

        name_block = sync_report.get("fields", {}).get("full_name", {})
        if (payload.accept_all_cv_updates and name_block.get("status") in ("CONFLICT", "NEW_IN_CV")) or payload.use_cv_full_name:
            if name_block.get("cv_value"):
                profile.full_name = name_block["cv_value"].strip()

        if payload.accept_all_cv_updates:
            for card in sync_report.get("experiences", []):
                if card["status"] == "CONFLICT" and card.get("profile_experience_id") and card.get("cv_value"):
                    target = next((e for e in profile.experiences if str(e.id) == card["profile_experience_id"]), None)
                    cv_val = card["cv_value"]
                    if target:
                        target.company_name = cv_val["company_name"]
                        target.job_title = cv_val["job_title"]
                        if cv_val.get("start_month"):
                            target.start_month = cv_val["start_month"]
                        if cv_val.get("start_year"):
                            target.start_year = cv_val["start_year"]
                        target.is_current = bool(cv_val.get("is_current"))
                        if target.is_current:
                            target.end_month = None
                            target.end_year = None
                        else:
                            if cv_val.get("end_month"):
                                target.end_month = cv_val["end_month"]
                            if cv_val.get("end_year"):
                                target.end_year = cv_val["end_year"]
                elif card["status"] == "NEW_IN_CV" and card.get("cv_value"):
                    cv_val = card["cv_value"]
                    profile.experiences.append(
                        CandidateExperience(
                            company_name=cv_val["company_name"],
                            job_title=cv_val["job_title"],
                            employment_type="FULL_TIME",
                            start_month=cv_val.get("start_month") or 1,
                            start_year=cv_val["start_year"],
                            end_month=None if cv_val.get("is_current") else (cv_val.get("end_month") or 12),
                            end_year=None if cv_val.get("is_current") else (cv_val.get("end_year") or cv_val["start_year"]),
                            is_current=bool(cv_val.get("is_current")),
                        )
                    )
        else:
            for dec in payload.experience_decisions:
                if dec.action == "KEEP_PROFILE" or dec.cv_index is None or not (0 <= dec.cv_index < len(cv_exps)):
                    continue
                cv_val = cv_exps[dec.cv_index]
                if dec.action == "USE_CV" and dec.profile_experience_id:
                    target = next((e for e in profile.experiences if e.id == dec.profile_experience_id), None)
                    if target:
                        target.company_name = cv_val["company_name"]
                        target.job_title = cv_val["job_title"]
                        if cv_val.get("start_month"):
                            target.start_month = cv_val["start_month"]
                        if cv_val.get("start_year"):
                            target.start_year = cv_val["start_year"]
                        target.is_current = bool(cv_val.get("is_current"))
                elif dec.action == "ADD_FROM_CV":
                    profile.experiences.append(
                        CandidateExperience(
                            company_name=cv_val["company_name"],
                            job_title=cv_val["job_title"],
                            employment_type="FULL_TIME",
                            start_month=cv_val.get("start_month") or 1,
                            start_year=cv_val["start_year"],
                            end_month=None if cv_val.get("is_current") else (cv_val.get("end_month") or 12),
                            end_year=None if cv_val.get("is_current") else (cv_val.get("end_year") or cv_val["start_year"]),
                            is_current=bool(cv_val.get("is_current")),
                        )
                    )

        if payload.accept_all_cv_updates:
            for card in sync_report.get("educations", []):
                if card["status"] == "CONFLICT" and card.get("profile_education_id") and card.get("cv_value"):
                    target = next((ed for ed in profile.educations if str(ed.id) == card["profile_education_id"]), None)
                    cv_val = card["cv_value"]
                    if target:
                        target.qualification = cv_val["qualification"]
                        if cv_val.get("institution"):
                            target.institution = cv_val["institution"]
                        if cv_val.get("graduation_year"):
                            target.graduation_year = cv_val["graduation_year"]
                elif card["status"] == "NEW_IN_CV" and card.get("cv_value"):
                    cv_val = card["cv_value"]
                    profile.educations.append(
                        CandidateEducation(
                            qualification=cv_val["qualification"],
                            institution=cv_val.get("institution") or "Not specified",
                            graduation_year=cv_val["graduation_year"],
                            is_currently_studying=False,
                        )
                    )
        else:
            for dec in payload.education_decisions:
                if dec.action == "KEEP_PROFILE" or dec.cv_index is None or not (0 <= dec.cv_index < len(cv_edus)):
                    continue
                cv_val = cv_edus[dec.cv_index]
                if dec.action == "USE_CV" and dec.profile_education_id:
                    target = next((ed for ed in profile.educations if ed.id == dec.profile_education_id), None)
                    if target:
                        target.qualification = cv_val["qualification"]
                        if cv_val.get("institution"):
                            target.institution = cv_val["institution"]
                        if cv_val.get("graduation_year"):
                            target.graduation_year = cv_val["graduation_year"]
                elif dec.action == "ADD_FROM_CV":
                    profile.educations.append(
                        CandidateEducation(
                            qualification=cv_val["qualification"],
                            institution=cv_val.get("institution") or "Not specified",
                            graduation_year=cv_val["graduation_year"],
                            is_currently_studying=False,
                        )
                    )

        skills_to_add = (
            sync_report.get("skills", {}).get("new_in_cv", [])
            if payload.accept_all_cv_updates
            else payload.add_skills
        )
        existing_skill_keys = {s.canonical_name.lower() for s in profile.skills}
        for raw_sk in skills_to_add:
            canon = normalize_skill_tag(raw_sk)
            if canon and canon.lower() not in existing_skill_keys:
                existing_skill_keys.add(canon.lower())
                profile.skills.append(
                    CandidateSkill(raw_name=raw_sk.strip(), canonical_name=canon, is_pinned=False)
                )

        CandidateService._recalculate_metrics(profile, user)
        updated_sync = compute_cv_profile_sync(profile=profile, user=user, parsed_cv=parsed_cv)
        analysis.sync_report_json = updated_sync
        profile.cv_match_score = updated_sync.get("match_percentage")

        completeness_score = profile.completeness_score
        total_experience_months = profile.total_experience_months
        cv_quality_score = float(profile.cv_quality_score) if profile.cv_quality_score is not None else None
        cv_match_score = profile.cv_match_score

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_CV_SYNC_APPLIED",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()

        return {
            "message": "Your selected resume updates are now live on your Works24 profile.",
            "completeness_score": completeness_score,
            "total_experience_months": total_experience_months,
            "cv_quality_score": cv_quality_score,
            "cv_match_score": cv_match_score,
            "sync_report": updated_sync,
        }