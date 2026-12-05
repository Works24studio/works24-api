from app.platform.modules.jobs.constants import (
    EXPERIENCE_RANGE_MONTH_BOUNDS,
    NOTICE_PERIOD_MAX_DAYS,
)
from app.shared.intelligence.normalizers import normalize_skill_tag
from app.shared.models.candidate import CandidateProfile
from app.shared.models.job import Job

CITY_CLUSTER_ALIASES: dict[str, str] = {
    "bangalore": "bengaluru",
    "bengaluru": "bengaluru",
    "gurgaon": "delhi-ncr",
    "gurugram": "delhi-ncr",
    "noida": "delhi-ncr",
    "greater noida": "delhi-ncr",
    "new delhi": "delhi-ncr",
    "delhi": "delhi-ncr",
    "delhi ncr": "delhi-ncr",
    "faridabad": "delhi-ncr",
    "ghaziabad": "delhi-ncr",
    "navi mumbai": "mumbai",
    "thane": "mumbai",
    "mumbai": "mumbai",
    "secunderabad": "hyderabad",
    "hyderabad": "hyderabad",
    "pimpri-chinchwad": "pune",
    "pune": "pune",
}


def _canonical_city(city: str | None) -> str:
    if not city:
        return ""
    cleaned = " ".join(city.strip().lower().split())
    return CITY_CLUSTER_ALIASES.get(cleaned, cleaned)


def compute_skill_gap(profile: CandidateProfile, job: Job) -> dict:
    candidate_skills_map = {s.canonical_name.lower(): s.canonical_name for s in (profile.skills or [])}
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
        summary = "This listing doesn't restrict to specific skill tags—your overall experience and role alignment carry the most weight."
    elif matched and missing:
        have_str = " and ".join(matched[:2]) if len(matched) <= 2 else f"{', '.join(matched[:2])}, and {len(matched) - 2} more"
        need_str = " and ".join(missing[:2]) if len(missing) <= 2 else f"{', '.join(missing[:2])}, and {len(missing) - 2} more"
        summary = f"You already bring {have_str}. Highlighting {need_str} on your profile will make your application even stronger."
    elif matched and not missing:
        summary = f"Strong match — you already have all {total} core skills listed for this role."
    else:
        need_str = ", ".join(missing[:3])
        summary = f"This role emphasizes {need_str}. If you've worked with any of these, add them to your profile before applying."

    return {
        "auth_required": False,
        "matched_count": len(matched),
        "total_required_count": total,
        "matched_skills": matched,
        "missing_skills": missing,
        "summary_copy": summary,
    }


def score_job_for_candidate(profile: CandidateProfile, job: Job) -> dict:
    reasons: list[str] = []
    skill_gap = compute_skill_gap(profile, job)
    total_req = skill_gap["total_required_count"]
    matched_cnt = skill_gap["matched_count"]

    # 1. Skills Overlap (45 pts)
    if total_req > 0:
        skill_pts = round((matched_cnt / total_req) * 45.0, 1)
        if matched_cnt > 0:
            reasons.append(f"Matches {matched_cnt} of {total_req} core skills.")
    else:
        skill_pts = 30.0

    # 2. Experience Range Fit (25 pts)
    cand_months = profile.total_experience_months or 0
    min_m, max_m = EXPERIENCE_RANGE_MONTH_BOUNDS.get(job.experience_range or "ANY", (0, 600))
    if min_m <= cand_months <= max_m:
        exp_pts = 25.0
        reasons.append("Fits your experience level.")
    elif abs(cand_months - min_m) <= 12 or abs(cand_months - max_m) <= 12:
        exp_pts = 15.0
    else:
        exp_pts = 5.0

    # 3. Location & Workplace Mode (20 pts)
    loc_pts = 0.0
    pref_locs = {_canonical_city(c) for c in (profile.preferred_work_locations or []) if c}
    if profile.current_city:
        pref_locs.add(_canonical_city(profile.current_city))
    pref_locs.discard("")

    job_loc_canon = _canonical_city(job.job_location)
    loc_match = job.workplace_type == "REMOTE" or (bool(job_loc_canon) and job_loc_canon in pref_locs)
    if loc_match:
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

    if mode_match and loc_match:
        mode_label = job.workplace_type.capitalize()
        reasons.append(f"{mode_label} role in your preferred location.")
    elif job.workplace_type == "REMOTE":
        reasons.append("Remote role open to your location.")
    elif job_loc_canon and job_loc_canon in pref_locs:
        reasons.append(f"Located in your preferred city ({job.job_location}).")

    # 4. Notice Period & CTC Alignment (10 pts)
    pref_pts = 0.0
    max_allowed_days = NOTICE_PERIOD_MAX_DAYS.get(job.max_notice_period or "ANY", 365)
    cand_notice = 0 if profile.availability_type == "IMMEDIATE" else (profile.notice_period_days or 30)
    if cand_notice <= max_allowed_days:
        pref_pts += 5.0

    ctc_ref = profile.expected_annual_ctc_min or profile.expected_annual_ctc_max
    if ctc_ref and job.salary_max_lpa:
        expected_lpa = float(ctc_ref) / 100000.0
        if expected_lpa <= 0 or float(job.salary_max_lpa) >= expected_lpa * 0.9:
            pref_pts += 5.0
    else:
        pref_pts += 4.0

    total_score = int(round(min(100.0, skill_pts + exp_pts + loc_pts + pref_pts)))
    explanation = " ".join(reasons) if reasons else "Matches your Works24 career profile preferences."

    return {
        "match_score": total_score,
        "match_explanation": explanation,
        "skill_gap": skill_gap,
    }