import json
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.platform_ops.schemas import (
    AiFeatureBreakdownItem,
    AiUsageSummaryResponse,
    PlatformSettingsPayload,
)
from app.core.audit import log_audit_event
from app.core.redis import get_redis
from app.shared.models.application import JobApplication
from app.shared.models.candidate import CandidateProfile
from app.shared.models.user import User

SETTINGS_REDIS_KEY = "admin:platform_settings:v1"


class AdminPlatformOpsService:
    @staticmethod
    async def get_ai_usage_summary(db: AsyncSession) -> AiUsageSummaryResponse:
        cand_row = (
            await db.execute(
                select(
                    func.count(CandidateProfile.id),
                    func.count(
                        case((CandidateProfile.cv_filename.is_not(None), 1))
                    ),
                    func.count(
                        case((CandidateProfile.cv_quality_score.is_not(None), 1))
                    ),
                    func.count(
                        case(
                            (
                                (CandidateProfile.cv_filename.is_not(None))
                                & (CandidateProfile.cv_quality_score.is_(None)),
                                1,
                            )
                        )
                    ),
                    func.coalesce(func.avg(CandidateProfile.cv_quality_score), 0),
                )
            )
        ).one()

        total_profiles = int(cand_row[0] or 0)
        resumes_uploaded = int(cand_row[1] or 0)
        resumes_parsed = int(cand_row[2] or 0)
        resumes_unreadable = int(cand_row[3] or 0)
        avg_cv_quality = round(float(cand_row[4] or 0), 2)

        app_row = (
            await db.execute(
                select(
                    func.count(
                        case((JobApplication.ai_match_score > 0, 1))
                    ),
                    func.count(
                        case((JobApplication.ai_match_score >= 75, 1))
                    ),
                    func.count(
                        case(
                            (
                                (JobApplication.ai_match_score >= 50)
                                & (JobApplication.ai_match_score < 75),
                                1,
                            )
                        )
                    ),
                    func.coalesce(
                        func.avg(
                            case(
                                (
                                    JobApplication.ai_match_score > 0,
                                    JobApplication.ai_match_score,
                                )
                            )
                        ),
                        0,
                    ),
                )
            )
        ).one()

        total_matches = int(app_row[0] or 0)
        strong_matches = int(app_row[1] or 0)
        moderate_matches = int(app_row[2] or 0)
        avg_match_score = round(float(app_row[3] or 0), 1)

        parse_tokens = resumes_parsed * 1850
        match_tokens = total_matches * 920
        parse_cost_inr = round((parse_tokens / 1000) * 0.42, 2)
        match_cost_inr = round((match_tokens / 1000) * 0.25, 2)

        return AiUsageSummaryResponse(
            total_candidate_profiles=total_profiles,
            resumes_uploaded_count=resumes_uploaded,
            resumes_parsed_count=resumes_parsed,
            resumes_unreadable_count=resumes_unreadable,
            total_ai_match_evaluations=total_matches,
            strong_matches_count=strong_matches,
            moderate_matches_count=moderate_matches,
            average_ai_match_score=avg_match_score,
            average_cv_quality_score=avg_cv_quality,
            estimated_total_tokens=parse_tokens + match_tokens,
            estimated_total_cost_inr=round(parse_cost_inr + match_cost_inr, 2),
            feature_breakdown=[
                AiFeatureBreakdownItem(
                    feature="Works24 Pulse Resume Parsing & Quality Scoring",
                    total_runs=resumes_parsed,
                    estimated_tokens=parse_tokens,
                    estimated_cost_inr=parse_cost_inr,
                    status="OPERATIONAL",
                ),
                AiFeatureBreakdownItem(
                    feature="Job-to-Candidate AI Fit & Skill Gap Evaluation",
                    total_runs=total_matches,
                    estimated_tokens=match_tokens,
                    estimated_cost_inr=match_cost_inr,
                    status="OPERATIONAL",
                ),
            ],
        )

    @staticmethod
    async def get_platform_settings() -> PlatformSettingsPayload:
        try:
            raw = await get_redis().get(SETTINGS_REDIS_KEY)
            if raw:
                return PlatformSettingsPayload.model_validate(json.loads(raw))
        except Exception:
            pass
        return PlatformSettingsPayload()

    @staticmethod
    async def update_platform_settings(
        db: AsyncSession,
        admin_user: User,
        payload: PlatformSettingsPayload,
    ) -> PlatformSettingsPayload:
        await get_redis().set(SETTINGS_REDIS_KEY, payload.model_dump_json())
        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action="PLATFORM_SETTINGS_UPDATED",
            resource_type="SYSTEM_SETTINGS",
            resource_id=admin_user.id,
        )
        await db.commit()
        return payload