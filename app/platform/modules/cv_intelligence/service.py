import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.storage import generate_signed_cv_url
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.candidate.service import CandidateService
from app.platform.modules.cv_intelligence.parser import compute_bytes_sha256, extract_and_parse_cv
from app.platform.modules.cv_intelligence.quality_scorer import score_cv_quality
from app.platform.modules.cv_intelligence.schemas import CvSyncApplyRequest
from app.platform.modules.cv_intelligence.sync_engine import compute_cv_profile_sync
from app.shared.intelligence.normalizers import normalize_skill_tag
from app.shared.models.candidate import CandidateEducation, CandidateExperience, CandidateSkill
from app.shared.models.cv_analysis import CandidateCvAnalysis
from app.shared.models.user import User


class CvQualityService:
    @staticmethod
    async def evaluate_cv_quality(
        db: AsyncSession,
        user: User,
        force_reparse: bool = False,
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        if not profile.cv_public_id:
            raise Works24Exception(
                message="Please upload a CV (PDF or DOCX) first to check your CV Quality Score.",
                status_code=400,
                code="CV_NOT_UPLOADED",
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
            and analysis.quality_report_json
        ):
            report = score_cv_quality(
                parsed_cv=analysis.parsed_cv_json,
                experience_mode=profile.experience_mode,
            )
            cv_filename = profile.cv_filename
            cv_sha256 = analysis.cv_sha256

            profile.cv_quality_score = report["total_score"]
            analysis.quality_score = report["total_score"]
            analysis.quality_report_json = report
            await db.commit()
            await db.refresh(analysis)

            return {
                "has_cv": True,
                "cv_filename": cv_filename,
                "cv_sha256": cv_sha256,
                "cached_hit": True,
                "quality_score": report["total_score"],
                "display_score": report.get("display_score"),
                "max_score": 10.0,
                "is_readable": report.get("is_readable", True),
                "headline_feedback": report["headline_feedback"],
                "breakdown": report["breakdown"],
                "improvement_tips": report["improvement_tips"],
                "strengths": report["strengths"],
                "analyzed_at": analysis.analyzed_at,
            }

        # Download private CV via time-limited signed Cloudinary URL
        signed_url = generate_signed_cv_url(profile.cv_public_id, expires_in_seconds=300)
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(signed_url)
            if resp.status_code != 200:
                raise Works24Exception(
                    message="Unable to fetch uploaded CV from storage for analysis.",
                    status_code=502,
                    code="CV_STORAGE_FETCH_FAILED",
                )
            cv_bytes = resp.content

        sha256_hash = compute_bytes_sha256(cv_bytes)
        file_ext = (profile.cv_filename or "").rsplit(".", 1)[-1].lower() if profile.cv_filename else "pdf"
        cv_filename = profile.cv_filename

        parsed_cv = extract_and_parse_cv(cv_bytes, file_ext=file_ext)
        report = score_cv_quality(parsed_cv=parsed_cv, experience_mode=profile.experience_mode)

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

        profile.cv_quality_score = report["total_score"]

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_CV_QUALITY_SCORED",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()
        await db.refresh(analysis)

        return {
            "has_cv": True,
            "cv_filename": cv_filename,
            "cv_sha256": analysis.cv_sha256,
            "cached_hit": False,
            "quality_score": report["total_score"],
            "display_score": report.get("display_score"),
            "max_score": 10.0,
            "is_readable": report.get("is_readable", True),
            "headline_feedback": report["headline_feedback"],
            "breakdown": report["breakdown"],
            "improvement_tips": report["improvement_tips"],
            "strengths": report["strengths"],
            "analyzed_at": analysis.analyzed_at,
        }


class CvSyncService:
    @staticmethod
    async def get_sync_comparison(db: AsyncSession, user: User) -> dict:
        quality_res = await CvQualityService.evaluate_cv_quality(db=db, user=user, force_reparse=False)

        # Re-hydrate profile with eager-loaded experiences, educations & skills after commit
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        cv_filename = profile.cv_filename

        stmt = select(CandidateCvAnalysis).where(CandidateCvAnalysis.candidate_profile_id == profile.id)
        analysis = (await db.execute(stmt)).scalar_one()

        sync_report = compute_cv_profile_sync(
            profile=profile,
            user=user,
            parsed_cv=analysis.parsed_cv_json,
        )
        analysis.sync_report_json = sync_report
        profile.cv_match_score = sync_report.get("match_percentage")
        await db.commit()

        return {
            "cv_filename": cv_filename,
            "quality_summary": {
                "quality_score": quality_res["quality_score"],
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
                message="Upload a CV before applying CV sync updates.",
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

        # 1. Full Name update
        name_block = sync_report.get("fields", {}).get("full_name", {})
        if (payload.accept_all_cv_updates and name_block.get("status") in ("CONFLICT", "NEW_IN_CV")) or payload.use_cv_full_name:
            if name_block.get("cv_value"):
                profile.full_name = name_block["cv_value"].strip()

        # 2. Experience updates (preserves MISSING_IN_CV records intact)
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

        # 3. Education updates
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

        # 4. Skills updates (deduplicated canonical tags)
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

        # 5. Recalculate Profile Completeness, Total Tenure & Re-run Sync Score
        CandidateService._recalculate_metrics(profile, user)
        updated_sync = compute_cv_profile_sync(profile=profile, user=user, parsed_cv=parsed_cv)
        analysis.sync_report_json = updated_sync
        profile.cv_match_score = updated_sync.get("match_percentage")

        # Capture scalar values before commit expires ORM objects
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
            "message": "Selected CV updates saved to your Works24 profile.",
            "completeness_score": completeness_score,
            "total_experience_months": total_experience_months,
            "cv_quality_score": cv_quality_score,
            "cv_match_score": cv_match_score,
            "sync_report": updated_sync,
        }