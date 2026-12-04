from app.platform.modules.jobs.constants import (
    EXPERIENCE_RANGE_MONTH_BOUNDS,
    NOTICE_PERIOD_MAX_DAYS,
)
from app.shared.intelligence.normalizers import normalize_skill_tag
from app.shared.models.candidate import CandidateProfile
from app.shared.models.job import Job


def compute_skill_gap(profile: CandidateProfile, job: Job) -> dict:
    """
    On each job page, shows the skills the candidate already has and the skills they could add or learn.
    Example: 'You have Microsoft Excel and Reporting. This role also asks for Power BI.'
    """
    candidate_skills_map = {s.canonical_name.lower(): s.canonical_name for s in profile.skills}
    job_target_skills = job.target_skills or []

    matched: list[str] = []
    missing: list[str] = []

    for raw_target in job_target_skills:
        canon = normalize_skill_tag(raw_target)
        if not canon:
            continue
        if canon.lower() in candidate_skills_map:
            matched.append(canon)
        else:
            missing.append(canon)

    matched = list(dict.fromkeys(matched))
    missing = list(dict.fromkeys(missing))
    total = len(matched) + len(missing)

    if total == 0:
        summary = "No specific target skills listed for this role."
    elif matched and missing:
        have_str = " and ".join(matched[:2]) if len(matched) <= 2 else f"{', '.join(matched[:2])}, and {len(matched) - 2} more"
        need_str = " and ".join(missing[:2]) if len(missing) <= 2 else f"{', '.join(missing[:2])}, and {len(missing) - 2} more"
        summary = f"You have {have_str}. This role also asks for {need_str}."
    elif matched and not missing:
        summary = f"Great fit! You already have all {total} target skills listed for this role."
    else:
        need_str = ", ".join(missing[:3])
        summary = f"This role asks for {need_str} — consider adding relevant skills or certifications to your profile."

    return {
        "auth_required": False,
        "matched_count": len(matched),
        "total_required_count": total,
        "matched_skills": matched,
        "missing_skills": missing,
        "summary_copy": summary,
    }


def score_job_for_candidate(profile: CandidateProfile, job: Job) -> dict:
    """
    Scores a job out of 100 for AI Match Jobs:
      - Skills Overlap (45 pts)
      - Experience Range Fit (25 pts)
      - Location & Workplace Mode (20 pts)
      - Notice Period & CTC Alignment (10 pts)
    """
    reasons: list[str] = []
    skill_gap = compute_skill_gap(profile, job)
    total_req = skill_gap["total_required_count"]
    matched_cnt = skill_gap["matched_count"]

    # 1. Skills Overlap (45 pts)
    if total_req > 0:
        skill_pts = round((matched_cnt / total_req) * 45.0, 1)
        if matched_cnt > 0:
            reasons.append(f"Matches {matched_cnt} of {total_req} required skills.")
    else:
        skill_pts = 30.0

    # 2. Experience Range Fit (25 pts)
    cand_months = profile.total_experience_months
    min_m, max_m = EXPERIENCE_RANGE_MONTH_BOUNDS.get(job.experience_range or "ANY", (0, 600))
    if min_m <= cand_months <= max_m:
        exp_pts = 25.0
        reasons.append("Matches your experience level.")
    elif abs(cand_months - min_m) <= 12 or abs(cand_months - max_m) <= 12:
        exp_pts = 15.0
    else:
        exp_pts = 5.0

    # 3. Location & Workplace Mode (20 pts)
    loc_pts = 0.0
    pref_locs = {c.strip().lower() for c in (profile.preferred_work_locations or []) if c}
    if profile.current_city:
        pref_locs.add(profile.current_city.strip().lower())

    job_loc_norm = (job.job_location or "").strip().lower()
    if job.workplace_type == "REMOTE":
        loc_pts += 12.0
    elif job_loc_norm and job_loc_norm in pref_locs:
        loc_pts += 12.0

    mode_match = False
    if profile.work_mode and job.workplace_type:
        if profile.work_mode.upper() == job.workplace_type.upper():
            loc_pts += 8.0
            mode_match = True
        else:
            loc_pts += 3.0
    else:
        loc_pts += 5.0

    if mode_match and (job.workplace_type == "REMOTE" or (job_loc_norm and job_loc_norm in pref_locs)):
        mode_label = job.workplace_type.capitalize()
        reasons.append(f"{mode_label} role in your preferred location.")
    elif job_loc_norm and job_loc_norm in pref_locs:
        reasons.append(f"Located in your preferred city ({job.job_location}).")

    # 4. Notice Period & CTC Alignment (10 pts)
    pref_pts = 0.0
    max_allowed_days = NOTICE_PERIOD_MAX_DAYS.get(job.max_notice_period or "ANY", 365)
    cand_notice = 0 if profile.availability_type == "IMMEDIATE" else (profile.notice_period_days or 30)
    if cand_notice <= max_allowed_days:
        pref_pts += 5.0

    if profile.expected_annual_ctc_min and job.salary_max_lpa:
        expected_lpa = float(profile.expected_annual_ctc_min) / 100000.0
        if float(job.salary_max_lpa) >= expected_lpa * 0.9:
            pref_pts += 5.0
    else:
        pref_pts += 4.0

    total_score = int(round(min(100.0, skill_pts + exp_pts + loc_pts + pref_pts)))
    explanation = " ".join(reasons) if reasons else "Aligns with your Works24 career profile."

    return {
        "match_score": total_score,
        "match_explanation": explanation,
        "skill_gap": skill_gap,
    }