from datetime import datetime, timezone
from app.platform.modules.candidate.tenure_engine import (
    calculate_merged_experience_months,
    format_tenure_label,
)
from app.shared.intelligence.normalizers import (
    is_initial_name_variant,
    mask_email_value,
    mask_phone_value,
    normalize_company_name,
    normalize_degree_name,
    normalize_person_name,
    normalize_phone_e164,
    normalize_skill_tag,
    normalize_title_name,
)
from app.shared.intelligence.similarity import string_similarity
from app.shared.models.candidate import CandidateProfile
from app.shared.models.user import User


def _dates_overlap(a: dict, b: dict) -> bool:
    now = datetime.now(timezone.utc)
    cur_abs = now.year * 12 + now.month
    a_start = a["start_year"] * 12 + (a.get("start_month") or 1)
    a_end = cur_abs if a.get("is_current") else ((a.get("end_year") or a["start_year"]) * 12 + (a.get("end_month") or 12))
    b_start = b["start_year"] * 12 + (b.get("start_month") or 1)
    b_end = cur_abs if b.get("is_current") else ((b.get("end_year") or b["start_year"]) * 12 + (b.get("end_month") or 12))
    return max(a_start, b_start) <= min(a_end, b_end)


def _score_date_pair(
    cv_month: int | None,
    cv_year: int | None,
    prof_month: int | None,
    prof_year: int | None,
    cv_current: bool = False,
    prof_current: bool = False,
    max_pts: float = 7.5,
) -> tuple[float, float, str, str | None]:
    """
    Returns (earned_pts, assessed_pts, status, note).
    Implements Date Precision Splitting: if CV states '2023' and Profile states 'August 2023',
    awards 50% (3.75 of 7.5) for matching year and marks remaining 3.75 as PENDING.
    """
    if cv_current and prof_current:
        return max_pts, max_pts, "MATCHED", None
    if cv_current != prof_current:
        return 0.0, max_pts, "CONFLICT", None
    if not cv_year or not prof_year:
        return 0.0, 0.0, "PENDING", "Date unavailable"
    if cv_year != prof_year:
        return 0.0, max_pts, "CONFLICT", None

    # Years match; check month precision
    if cv_month is not None and prof_month is not None:
        if cv_month == prof_month:
            return max_pts, max_pts, "MATCHED", None
        return max_pts * 0.5, max_pts, "CONFLICT", "Year matches · Month differs"

    # Year-only on one side -> Date Precision Splitting
    half = round(max_pts * 0.5, 2)
    return half, half, "NEEDS_REVIEW", "Year matches · Month unavailable"


def compute_cv_profile_sync(
    profile: CandidateProfile,
    user: User,
    parsed_cv: dict,
) -> dict:
    if not parsed_cv.get("is_readable", False):
        return {
            "is_readable": False,
            "header_badge": "Couldn’t verify",
            "match_percentage": None,
            "earned_points": 0.0,
            "assessed_weight": 0.0,
            "total_applicable_weight": 0.0,
            "popup_summary": {
                "heading": "CV review complete",
                "match_line": "Couldn’t verify · 0 of 6 checks verified",
                "difference_line": "Your uploaded PDF could not be read. Upload a text-based PDF or DOCX.",
            },
            "fields": {},
            "experiences": [],
            "educations": [],
            "skills": {},
        }

    earned_points = 0.0
    assessed_weight = 0.0
    total_applicable_weight = 100.0
    has_pending_or_review = False

    # ---------------------------------------------------------
    # 1. FULL NAME (10 pts)
    # ---------------------------------------------------------
    prof_name = profile.full_name or ""
    cv_name = parsed_cv.get("detected_name") or ""
    norm_prof_name = normalize_person_name(prof_name)
    norm_cv_name = normalize_person_name(cv_name)

    if not norm_prof_name and not norm_cv_name:
        total_applicable_weight -= 10.0
        name_diff = {"status": "MATCHED", "profile_value": prof_name, "cv_value": cv_name, "earned": 0.0, "weight": 0.0}
    elif norm_prof_name and not norm_cv_name:
        assessed_weight += 10.0
        name_diff = {"status": "MISSING_IN_CV", "profile_value": prof_name, "cv_value": None, "earned": 0.0, "weight": 10.0}
    elif norm_cv_name and not norm_prof_name:
        assessed_weight += 10.0
        name_diff = {"status": "NEW_IN_CV", "profile_value": None, "cv_value": cv_name, "earned": 0.0, "weight": 10.0}
    elif norm_prof_name == norm_cv_name:
        earned_points += 10.0
        assessed_weight += 10.0
        name_diff = {"status": "MATCHED", "profile_value": prof_name, "cv_value": cv_name, "earned": 10.0, "weight": 10.0}
    elif is_initial_name_variant(prof_name, cv_name) or string_similarity(norm_prof_name, norm_cv_name) >= 0.80:
        has_pending_or_review = True
        name_diff = {
            "status": "NEEDS_REVIEW",
            "profile_value": prof_name,
            "cv_value": cv_name,
            "note": "Initials or minor spelling variation detected",
            "earned": 0.0,
            "weight": 10.0,
        }
    else:
        assessed_weight += 10.0
        name_diff = {"status": "CONFLICT", "profile_value": prof_name, "cv_value": cv_name, "earned": 0.0, "weight": 10.0}

    # ---------------------------------------------------------
    # 2. EMAIL (5 pts) & PHONE (5 pts) — Masked in Comparison UI
    # ---------------------------------------------------------
    prof_email = (user.email or "").strip().lower()
    cv_emails = [e.strip().lower() for e in parsed_cv.get("emails", [])]
    cv_email = cv_emails[0] if cv_emails else None

    if prof_email and cv_email:
        assessed_weight += 5.0
        if prof_email in cv_emails:
            earned_points += 5.0
            email_status = "MATCHED"
            email_earned = 5.0
        else:
            email_status = "CONFLICT"
            email_earned = 0.0
    elif prof_email:
        assessed_weight += 5.0
        email_status = "MISSING_IN_CV"
        email_earned = 0.0
    else:
        total_applicable_weight -= 5.0
        email_status = "MATCHED"
        email_earned = 0.0

    email_diff = {
        "status": email_status,
        "profile_value_masked": mask_email_value(prof_email),
        "cv_value_masked": mask_email_value(cv_email),
        "cv_raw_value": cv_email,
        "earned": email_earned,
        "weight": 5.0,
    }

    prof_phone_e164 = normalize_phone_e164(user.phone)
    cv_phones_e164 = [normalize_phone_e164(p) for p in parsed_cv.get("phones", []) if normalize_phone_e164(p)]
    cv_phone_e164 = cv_phones_e164[0] if cv_phones_e164 else None

    if prof_phone_e164 and cv_phone_e164:
        assessed_weight += 5.0
        if prof_phone_e164 in cv_phones_e164:
            earned_points += 5.0
            phone_status = "MATCHED"
            phone_earned = 5.0
        else:
            phone_status = "CONFLICT"
            phone_earned = 0.0
    elif prof_phone_e164:
        assessed_weight += 5.0
        phone_status = "MISSING_IN_CV"
        phone_earned = 0.0
    elif cv_phone_e164:
        assessed_weight += 5.0
        phone_status = "NEW_IN_CV"
        phone_earned = 0.0
    else:
        total_applicable_weight -= 5.0
        phone_status = "MATCHED"
        phone_earned = 0.0

    phone_diff = {
        "status": phone_status,
        "profile_value_masked": mask_phone_value(prof_phone_e164),
        "cv_value_masked": mask_phone_value(cv_phone_e164),
        "cv_raw_value": cv_phone_e164,
        "earned": phone_earned,
        "weight": 5.0,
    }

    # ---------------------------------------------------------
    # 3. EMPLOYMENT HISTORY (45 pts) — Fresher Rule + 3-Pass Multi-Job Pairing
    # ---------------------------------------------------------
    prof_exps = [
        {
            "id": str(e.id),
            "company_name": e.company_name,
            "job_title": e.job_title,
            "start_month": e.start_month,
            "start_year": e.start_year,
            "end_month": e.end_month,
            "end_year": e.end_year,
            "is_current": e.is_current,
        }
        for e in profile.experiences
    ]
    cv_exps = parsed_cv.get("experiences", [])
    exp_cards: list[dict] = []

    if len(prof_exps) == 0 and len(cv_exps) == 0:
        # Fresher Rule 3.1: Exclude all 45 pts from assessed_weight (55 total applicable pts)
        total_applicable_weight -= 45.0
        exp_section_status = "NOT_APPLICABLE"
    else:
        exp_section_status = "APPLICABLE"
        matched_prof_idx: set[int] = set()
        matched_cv_idx: set[int] = set()
        paired_indices: list[tuple[int, int, str]] = []

        # Pass 1: Exact normalized company + overlapping dates
        for ci, c_exp in enumerate(cv_exps):
            c_comp = normalize_company_name(c_exp.get("company_name"))
            for pi, p_exp in enumerate(prof_exps):
                if pi in matched_prof_idx:
                    continue
                p_comp = normalize_company_name(p_exp.get("company_name"))
                if c_comp and c_comp == p_comp and _dates_overlap(c_exp, p_exp):
                    paired_indices.append((ci, pi, "PAIRED"))
                    matched_cv_idx.add(ci)
                    matched_prof_idx.add(pi)
                    break

        # Pass 2: Fuzzy company similarity (>= 0.85) + matching normalized title
        for ci, c_exp in enumerate(cv_exps):
            if ci in matched_cv_idx:
                continue
            c_comp = normalize_company_name(c_exp.get("company_name"))
            c_title = normalize_title_name(c_exp.get("job_title"))
            for pi, p_exp in enumerate(prof_exps):
                if pi in matched_prof_idx:
                    continue
                p_comp = normalize_company_name(p_exp.get("company_name"))
                p_title = normalize_title_name(p_exp.get("job_title"))
                if string_similarity(c_comp, p_comp) >= 0.85 and string_similarity(c_title, p_title) >= 0.85:
                    paired_indices.append((ci, pi, "PAIRED"))
                    matched_cv_idx.add(ci)
                    matched_prof_idx.add(pi)
                    break

        # Pass 3: Same company with multiple unlinked entries -> NEEDS_REVIEW
        for ci, c_exp in enumerate(cv_exps):
            if ci in matched_cv_idx:
                continue
            c_comp = normalize_company_name(c_exp.get("company_name"))
            for pi, p_exp in enumerate(prof_exps):
                if pi in matched_prof_idx:
                    continue
                p_comp = normalize_company_name(p_exp.get("company_name"))
                if c_comp and string_similarity(c_comp, p_comp) >= 0.85:
                    paired_indices.append((ci, pi, "NEEDS_REVIEW"))
                    matched_cv_idx.add(ci)
                    matched_prof_idx.add(pi)
                    break

        total_distinct_entries = len(paired_indices) + (len(cv_exps) - len(matched_cv_idx)) + (len(prof_exps) - len(matched_prof_idx))
        entry_weight = 45.0 / max(1, total_distinct_entries)
        scale = entry_weight / 45.0

        for ci, pi, pair_mode in paired_indices:
            c_exp = cv_exps[ci]
            p_exp = prof_exps[pi]
            if pair_mode == "NEEDS_REVIEW":
                has_pending_or_review = True
                exp_cards.append(
                    {
                        "status": "NEEDS_REVIEW",
                        "profile_experience_id": p_exp["id"],
                        "profile_value": p_exp,
                        "cv_value": c_exp,
                        "note": "Multiple roles at same company — confirm pairing before scoring",
                    }
                )
                continue

            comp_sim = string_similarity(
                normalize_company_name(c_exp.get("company_name")),
                normalize_company_name(p_exp.get("company_name")),
            )
            title_sim = string_similarity(
                normalize_title_name(c_exp.get("job_title")),
                normalize_title_name(p_exp.get("job_title")),
            )

            comp_pts = (15.0 if comp_sim >= 0.85 else 0.0) * scale
            title_pts = (15.0 if title_sim >= 0.85 else 0.0) * scale

            s_earned, s_assessed, s_status, s_note = _score_date_pair(
                c_exp.get("start_month"), c_exp.get("start_year"),
                p_exp.get("start_month"), p_exp.get("start_year"),
                max_pts=7.5,
            )
            e_earned, e_assessed, e_status, e_note = _score_date_pair(
                c_exp.get("end_month"), c_exp.get("end_year"),
                p_exp.get("end_month"), p_exp.get("end_year"),
                cv_current=bool(c_exp.get("is_current")),
                prof_current=bool(p_exp.get("is_current")),
                max_pts=7.5,
            )

            if "NEEDS_REVIEW" in (s_status, e_status):
                has_pending_or_review = True

            card_earned = round(comp_pts + title_pts + (s_earned + e_earned) * scale, 2)
            card_assessed = round((30.0 + s_assessed + e_assessed) * scale, 2)
            earned_points += card_earned
            assessed_weight += card_assessed

            is_exact_match = comp_sim >= 0.85 and title_sim >= 0.85 and s_status == "MATCHED" and e_status == "MATCHED"
            exp_cards.append(
                {
                    "status": "MATCHED" if is_exact_match else ("NEEDS_REVIEW" if "NEEDS_REVIEW" in (s_status, e_status) else "CONFLICT"),
                    "profile_experience_id": p_exp["id"],
                    "profile_value": p_exp,
                    "cv_value": c_exp,
                    "date_notes": [n for n in (s_note, e_note) if n],
                    "earned": card_earned,
                    "assessed": card_assessed,
                }
            )

        for ci, c_exp in enumerate(cv_exps):
            if ci not in matched_cv_idx:
                assessed_weight += round(entry_weight, 2)
                exp_cards.append(
                    {
                        "status": "NEW_IN_CV",
                        "profile_experience_id": None,
                        "profile_value": None,
                        "cv_value": c_exp,
                        "earned": 0.0,
                        "assessed": round(entry_weight, 2),
                    }
                )

        for pi, p_exp in enumerate(prof_exps):
            if pi not in matched_prof_idx:
                assessed_weight += round(entry_weight, 2)
                exp_cards.append(
                    {
                        "status": "MISSING_IN_CV",
                        "profile_experience_id": p_exp["id"],
                        "profile_value": p_exp,
                        "cv_value": None,
                        "earned": 0.0,
                        "assessed": round(entry_weight, 2),
                    }
                )

    # ---------------------------------------------------------
    # 4. EDUCATION (20 pts: Qualification 8, Institution 7, Year 5)
    # ---------------------------------------------------------
    prof_edus = [
        {
            "id": str(ed.id),
            "qualification": ed.qualification,
            "institution": ed.institution,
            "graduation_year": ed.graduation_year,
        }
        for ed in profile.educations
    ]
    cv_edus = parsed_cv.get("educations", [])
    edu_cards: list[dict] = []

    if len(prof_edus) == 0 and len(cv_edus) == 0:
        total_applicable_weight -= 20.0
    else:
        matched_pe: set[int] = set()
        matched_ce: set[int] = set()
        edu_pairs: list[tuple[int, int]] = []

        for ci, c_ed in enumerate(cv_edus):
            c_deg = normalize_degree_name(c_ed.get("qualification"))
            c_inst = normalize_company_name(c_ed.get("institution"))
            for pi, p_ed in enumerate(prof_edus):
                if pi in matched_pe:
                    continue
                p_deg = normalize_degree_name(p_ed.get("qualification"))
                p_inst = normalize_company_name(p_ed.get("institution"))
                if (c_deg and string_similarity(c_deg, p_deg) >= 0.85) or (
                    c_inst and string_similarity(c_inst, p_inst) >= 0.85
                ):
                    edu_pairs.append((ci, pi))
                    matched_ce.add(ci)
                    matched_pe.add(pi)
                    break

        total_edu_entries = len(edu_pairs) + (len(cv_edus) - len(matched_ce)) + (len(prof_edus) - len(matched_pe))
        edu_weight = 20.0 / max(1, total_edu_entries)
        e_scale = edu_weight / 20.0

        for ci, pi in edu_pairs:
            c_ed = cv_edus[ci]
            p_ed = prof_edus[pi]
            deg_match = string_similarity(
                normalize_degree_name(c_ed.get("qualification")),
                normalize_degree_name(p_ed.get("qualification")),
            ) >= 0.85
            inst_match = (
                not c_ed.get("institution")
                or string_similarity(
                    normalize_company_name(c_ed.get("institution")),
                    normalize_company_name(p_ed.get("institution")),
                ) >= 0.85
            )
            year_match = c_ed.get("graduation_year") == p_ed.get("graduation_year")

            card_earned = round(((8.0 if deg_match else 0.0) + (7.0 if inst_match else 0.0) + (5.0 if year_match else 0.0)) * e_scale, 2)
            card_assessed = round(20.0 * e_scale, 2)
            earned_points += card_earned
            assessed_weight += card_assessed

            edu_cards.append(
                {
                    "status": "MATCHED" if (deg_match and inst_match and year_match) else "CONFLICT",
                    "profile_education_id": p_ed["id"],
                    "profile_value": p_ed,
                    "cv_value": c_ed,
                    "earned": card_earned,
                    "assessed": card_assessed,
                }
            )

        for ci, c_ed in enumerate(cv_edus):
            if ci not in matched_ce:
                assessed_weight += round(edu_weight, 2)
                edu_cards.append(
                    {
                        "status": "NEW_IN_CV",
                        "profile_education_id": None,
                        "profile_value": None,
                        "cv_value": c_ed,
                        "earned": 0.0,
                        "assessed": round(edu_weight, 2),
                    }
                )

        for pi, p_ed in enumerate(prof_edus):
            if pi not in matched_pe:
                assessed_weight += round(edu_weight, 2)
                edu_cards.append(
                    {
                        "status": "MISSING_IN_CV",
                        "profile_education_id": p_ed["id"],
                        "profile_value": p_ed,
                        "cv_value": None,
                        "earned": 0.0,
                        "assessed": round(edu_weight, 2),
                    }
                )

    # ---------------------------------------------------------
    # 5. SKILLS (15 pts — Jaccard Overlap)
    # ---------------------------------------------------------
    prof_skills_map = {s.canonical_name.lower(): s.canonical_name for s in profile.skills}
    cv_skills_map = {}
    for raw_sk in parsed_cv.get("extracted_skills", []):
        canon = normalize_skill_tag(raw_sk)
        if canon:
            cv_skills_map[canon.lower()] = canon

    prof_set = set(prof_skills_map.keys())
    cv_set = set(cv_skills_map.keys())
    union_set = prof_set | cv_set

    if not union_set:
        total_applicable_weight -= 15.0
        skills_diff = {
            "status": "MATCHED",
            "shared_skills": [],
            "new_in_cv": [],
            "missing_in_cv": [],
            "earned": 0.0,
            "assessed": 0.0,
        }
    else:
        shared_keys = sorted(prof_set & cv_set)
        new_in_cv_keys = sorted(cv_set - prof_set)
        missing_in_cv_keys = sorted(prof_set - cv_set)

        skill_earned = round((len(shared_keys) / len(union_set)) * 15.0, 2)
        earned_points += skill_earned
        assessed_weight += 15.0

        sk_status = "MATCHED" if (not new_in_cv_keys and not missing_in_cv_keys) else (
            "NEW_IN_CV" if new_in_cv_keys and not missing_in_cv_keys else "CONFLICT"
        )
        skills_diff = {
            "status": sk_status,
            "shared_skills": [prof_skills_map[k] for k in shared_keys],
            "new_in_cv": [cv_skills_map[k] for k in new_in_cv_keys],
            "missing_in_cv": [prof_skills_map[k] for k in missing_in_cv_keys],
            "earned": skill_earned,
            "assessed": 15.0,
        }

    # ---------------------------------------------------------
    # DYNAMIC DENOMINATOR & BADGE RULES (Section 3.4)
    # ---------------------------------------------------------
    earned_points = round(earned_points, 2)
    assessed_weight = round(assessed_weight, 2)
    total_applicable_weight = round(total_applicable_weight, 2)

    if assessed_weight <= 0:
        match_pct = None
        header_badge = "More information needed"
    else:
        match_pct = int(round((earned_points / assessed_weight) * 100))
        if (
            not has_pending_or_review
            and assessed_weight == total_applicable_weight
            and match_pct == 100
        ):
            header_badge = "100% match"
        elif has_pending_or_review or assessed_weight < total_applicable_weight:
            header_badge = f"Partial comparison · {match_pct}% match · {int(round(earned_points))} of {int(round(assessed_weight))} applicable points assessed"
        else:
            header_badge = f"{match_pct}% match"

    # ---------------------------------------------------------
    # 6-CHECK CV REVIEW POP-UP SUMMARY (Website Rules)
    # ---------------------------------------------------------
    cv_total_months = calculate_merged_experience_months(
        [type("ExpObj", (), e) for e in cv_exps]
    )
    prof_total_months = profile.total_experience_months

    checks = [
        ("Full Name", name_diff["status"] == "MATCHED", bool(prof_name or cv_name)),
        (
            "Latest Job Title",
            bool(exp_cards) and exp_cards[0]["status"] == "MATCHED",
            exp_section_status == "APPLICABLE",
        ),
        (
            "Latest Employer",
            bool(exp_cards) and exp_cards[0]["status"] == "MATCHED",
            exp_section_status == "APPLICABLE",
        ),
        (
            "Total Work Experience",
            abs(cv_total_months - prof_total_months) <= 1,
            exp_section_status == "APPLICABLE",
        ),
        (
            "Qualification",
            bool(edu_cards) and edu_cards[0]["status"] == "MATCHED",
            bool(prof_edus or cv_edus),
        ),
        (
            "Key Skills",
            len(skills_diff["shared_skills"]) > 0 and len(skills_diff["new_in_cv"]) == 0,
            bool(union_set),
        ),
    ]
    applicable_checks = [c for c in checks if c[2]]
    matched_checks_count = sum(1 for c in applicable_checks if c[1])
    total_checks_count = len(applicable_checks)

    difference_notes: list[str] = []
    if exp_section_status == "APPLICABLE" and abs(cv_total_months - prof_total_months) > 1:
        difference_notes.append(
            f"Your profile shows {format_tenure_label(prof_total_months)} of experience. Your CV shows {format_tenure_label(cv_total_months)}."
        )
    if skills_diff["new_in_cv"]:
        difference_notes.append(
            f"Your CV lists {len(skills_diff['new_in_cv'])} additional skill(s): {', '.join(skills_diff['new_in_cv'][:5])}."
        )
    if name_diff["status"] in ("CONFLICT", "NEEDS_REVIEW"):
        difference_notes.append(f"Name differs: Profile '{prof_name}' vs. CV '{cv_name}'.")

    return {
        "is_readable": True,
        "header_badge": header_badge,
        "match_percentage": match_pct,
        "earned_points": earned_points,
        "assessed_weight": assessed_weight,
        "total_applicable_weight": total_applicable_weight,
        "is_partial_comparison": has_pending_or_review or (assessed_weight < total_applicable_weight),
        "popup_summary": {
            "heading": "CV review complete",
            "match_line": (
                f"{match_pct}% match · {matched_checks_count} of {total_checks_count} checks matched"
                if match_pct is not None
                else "More information needed"
            ),
            "difference_line": difference_notes[0] if difference_notes else "All verified sections align with your profile.",
        },
        "fields": {
            "full_name": name_diff,
            "email": email_diff,
            "phone": phone_diff,
        },
        "experiences": exp_cards,
        "educations": edu_cards,
        "skills": skills_diff,
    }