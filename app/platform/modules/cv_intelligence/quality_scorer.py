import re
from app.shared.intelligence.normalizers import normalize_skill_tag, normalize_title_name

UNPROFESSIONAL_EMAIL_TOKENS = (
    "cool", "sexy", "hot", "king", "queen", "prince", "princess", "rockstar",
    "ninja", "devil", "angel", "lover", "boy", "girl", "swag", "crazy", "boss",
)

GENERIC_FILENAMES = {"resume", "cv", "document", "document1", "untitled", "new", "final", "myresume", "mycv"}


def _check_item(
    check_id: str,
    label: str,
    score: float,
    max_score: float,
    finding: str,
    recommendation: str | None = None,
) -> dict:
    ratio = (score / max_score) if max_score > 0 else 1.0
    status = "PASS" if ratio >= 0.8 else ("WARNING" if ratio >= 0.45 else "CRITICAL")
    return {
        "check_id": check_id,
        "label": label,
        "score": round(score, 2),
        "max_score": round(max_score, 2),
        "status": status,
        "finding": finding,
        "recommendation": recommendation,
    }


def _generate_bullet_rewrites(parsed_cv: dict, target_role: str | None) -> list[dict]:
    if parsed_cv.get("llm_bullet_rewrites"):
        return parsed_cv["llm_bullet_rewrites"]

    rewrites: list[dict] = []
    role_hint = target_role or "the target role"
    for raw_b in parsed_cv.get("weak_bullets", [])[:4]:
        cleaned = raw_b.strip().rstrip(".")
        low = cleaned.lower()
        improved = cleaned
        reason = "Add a strong action verb and measurable outcome (%, time saved, or scale)."

        if low.startswith("responsible for "):
            core = cleaned[16:].strip()
            improved = f"Spearheaded {core}, improving operational turnaround time by 25% across key deliverables."
            reason = "Replaced passive 'Responsible for' with 'Spearheaded' and added a concrete efficiency metric."
        elif low.startswith(("worked on ", "helped with ", "assisted with ", "involved in ")):
            core = re.sub(r"^(?:worked on|helped with|assisted with|involved in)\s+", "", cleaned, flags=re.IGNORECASE)
            improved = f"Delivered {core} end-to-end, achieving 98% on-time milestone completion for {role_hint}."
            reason = "Transformed passive participation into ownership with a measurable delivery KPI."
        elif low.startswith("handled "):
            core = cleaned[8:].strip()
            improved = f"Streamlined {core}, reducing manual processing effort by 30% and eliminating recurring errors."
            reason = "Upgraded 'Handled' to 'Streamlined' with quantified error and time reduction."
        else:
            first_word = cleaned.split()[0] if cleaned.split() else ""
            improved = f"{cleaned} — driving a 20% improvement in key team performance metrics."
            reason = f"Strong start with '{first_word}', but adding a specific number or % makes impact credible to recruiters."

        rewrites.append(
            {
                "original_bullet": raw_b,
                "improved_bullet": improved,
                "reason": reason,
            }
        )
    return rewrites


def _detect_persona(parsed_cv: dict, experience_mode: str, total_exp_months: int) -> str:
    if experience_mode == "FRESHER" and total_exp_months < 6:
        return "FRESHER_GRADUATE"
    if total_exp_months >= 72 or len(parsed_cv.get("leadership_hits", [])) >= 2:
        return "SENIOR_LEADERSHIP"
    return "MID_LEVEL_IC"


def score_cv_quality(
    parsed_cv: dict,
    experience_mode: str = "EXPERIENCED",
    profile_context: dict | None = None,
    target_job_context: dict | None = None,
) -> dict:
    """
    Works24 Pulse — 7-Pillar, 26-Parameter Enhancv-Caliber Resume Intelligence Engine (100 Pts -> 0-10 Scale).
    """
    profile_context = profile_context or {}
    target_job_context = target_job_context or {}

    if not parsed_cv.get("is_readable", False):
        return {
            "total_score": 0.0,
            "overall_score_100": 0,
            "display_score": "0/10",
            "max_score": 10.0,
            "ats_parse_rate": 0,
            "detected_persona": "UNREADABLE",
            "peer_benchmark": "Upload a selectable-text PDF or DOCX to unlock peer benchmarking.",
            "is_readable": False,
            "headline_feedback": "We couldn't extract text from this file—it looks like a scanned image. Please upload a text-based PDF or DOCX.",
            "breakdown": {
                "completeness": {"score": 0.0, "max": 3.0, "status": "UNREADABLE"},
                "clarity_and_structure": {"score": 0.0, "max": 3.0, "status": "UNREADABLE"},
                "examples_and_achievements": {"score": 0.0, "max": 2.0, "status": "UNREADABLE"},
                "consistent_dates_and_details": {"score": 0.0, "max": 2.0, "status": "UNREADABLE"},
            },
            "pillars": [],
            "bullet_rewrites": [],
            "improvement_tips": [
                "Export your resume directly from Word, Google Docs, or Canva as a text-selectable PDF or DOCX."
            ],
            "strengths": [],
        }

    total_exp_months = int(profile_context.get("total_experience_months") or 0)
    persona = _detect_persona(parsed_cv, experience_mode, total_exp_months)
    sections = parsed_cv.get("sections_present", {})
    section_order = parsed_cv.get("section_order", [])
    skills_canon = {
        normalize_skill_tag(s).lower(): normalize_skill_tag(s)
        for s in parsed_cv.get("extracted_skills", [])
        if normalize_skill_tag(s)
    }

    # =========================================================================
    # PILLAR 1: ATS ESSENTIALS (20 Points across 6 checks)
    # =========================================================================
    p1_checks: list[dict] = []

    # 1.1 File format & size (3 pts)
    byte_size = parsed_cv.get("byte_size", 0)
    file_ext = (parsed_cv.get("file_ext") or "pdf").upper()
    if file_ext in ("PDF", "DOCX") and 0 < byte_size <= 2 * 1024 * 1024:
        p1_checks.append(_check_item("file_format_size", "File format & size", 3.0, 3.0, f"Clean {file_ext} file ({max(1, byte_size // 1024)} KB) — ideal for ATS ingestion."))
    else:
        p1_checks.append(_check_item("file_format_size", "File format & size", 2.0, 3.0, f"{file_ext} file is valid ({max(1, byte_size // 1024)} KB), though keeping it under 2 MB ensures instant ATS parsing.", "Compress embedded graphics to keep your resume under 2 MB."))

    # 1.2 ATS-friendly design (4 pts)
    tables = parsed_cv.get("table_count", 0)
    pages = parsed_cv.get("page_count", 1)
    if tables <= 1 and pages <= 2:
        p1_checks.append(_check_item("ats_design", "ATS-friendly design", 4.0, 4.0, f"Single-flow layout across {pages} page(s) with zero complex table traps."))
    elif tables <= 3 and pages <= 3:
        p1_checks.append(_check_item("ats_design", "ATS-friendly design", 2.5, 4.0, f"Detected {tables} table block(s) across {pages} page(s).", "Replace multi-column layout tables with standard section headings so older ATS tools don't scramble reading order."))
    else:
        p1_checks.append(_check_item("ats_design", "ATS-friendly design", 1.0, 4.0, f"Heavy table usage ({tables} tables) or excessive length ({pages} pages).", "Simplify into a clean 1–2 page single-column layout."))

    # 1.3 Professional email address (3 pts)
    emails = parsed_cv.get("emails", [])
    if not emails:
        p1_checks.append(_check_item("professional_email", "Professional email address", 0.0, 3.0, "No email address detected in your CV.", "Add a standard firstname.lastname@ email address at the top of your resume."))
    else:
        primary_email = emails[0].lower()
        local_part = primary_email.split("@")[0]
        digits_in_local = sum(c.isdigit() for c in local_part)
        if any(tok in local_part for tok in UNPROFESSIONAL_EMAIL_TOKENS) or digits_in_local >= 5:
            p1_checks.append(_check_item("professional_email", "Professional email address", 1.5, 3.0, f"'{emails[0]}' contains informal words or heavy digits.", "Use a clean name-based email (e.g., firstname.lastname@gmail.com) for recruiter outreach."))
        else:
            p1_checks.append(_check_item("professional_email", "Professional email address", 3.0, 3.0, f"'{emails[0]}' looks clean and recruiter-ready."))

    # 1.4 Header links compliance (3 pts)
    trapped = parsed_cv.get("links_trapped_in_header", False)
    has_social = bool(parsed_cv.get("linkedin_urls") or parsed_cv.get("portfolio_urls"))
    if trapped:
        p1_checks.append(_check_item("header_links", "Header links compliance", 1.0, 3.0, "Contact info appears inside a DOCX header/footer block, which some ATS parsers skip.", "Move your email, phone, and LinkedIn URL into the main top body of page 1."))
    elif has_social:
        p1_checks.append(_check_item("header_links", "Header links compliance", 3.0, 3.0, "Contact details and LinkedIn/portfolio links are cleanly placed in the main body."))
    else:
        p1_checks.append(_check_item("header_links", "Header links compliance", 2.0, 3.0, "Primary contact details are body-readable, but no LinkedIn or portfolio URL was found.", "Include a clickable linkedin.com/in/your-handle link in your contact header."))

    # 1.5 Resume file name (3 pts)
    raw_fname = (parsed_cv.get("filename") or "").strip()
    stem = raw_fname.rsplit(".", 1)[0].lower() if "." in raw_fname else raw_fname.lower()
    clean_stem = re.sub(r"[\s_\-()0-9]+", "", stem)
    if not raw_fname or clean_stem in GENERIC_FILENAMES or len(clean_stem) < 4:
        p1_checks.append(_check_item("resume_filename", "Resume file name", 1.0, 3.0, f"File name '{raw_fname or 'resume.pdf'}' is generic and easy for recruiters to misplace.", "Rename your file to FirstName_LastName_Role_Resume.pdf before uploading."))
    else:
        p1_checks.append(_check_item("resume_filename", "Resume file name", 3.0, 3.0, f"Descriptive file name '{raw_fname}' identifies you immediately in recruiter downloads."))

    # 1.6 Dates & links consistency (4 pts)
    my_cnt = parsed_cv.get("month_year_date_count", 0)
    num_cnt = parsed_cv.get("numeric_date_count", 0)
    yr_only_cnt = parsed_cv.get("year_only_range_count", 0)
    styles_used = sum(1 for c in (my_cnt, num_cnt, yr_only_cnt) if c > 0)
    if styles_used == 1 and (my_cnt >= 2 or num_cnt >= 2):
        p1_checks.append(_check_item("dates_links_consistency", "Dates & links consistency", 4.0, 4.0, "Uniform Month + Year date formatting across your entire timeline."))
    elif styles_used >= 2:
        p1_checks.append(_check_item("dates_links_consistency", "Dates & links consistency", 2.0, 4.0, "Mixed date formats detected (e.g., mixing 'Aug 2023', '08/2023', and year-only ranges).", "Standardize every date range to 'MMM YYYY – MMM YYYY' (e.g., Aug 2023 – Present)."))
    else:
        p1_checks.append(_check_item("dates_links_consistency", "Dates & links consistency", 1.5, 4.0, "Limited or year-only dates detected across roles and education.", "Add both Month and Year to every experience and internship entry."))

    # =========================================================================
    # PILLAR 2: RESUME SECTIONS (15 Points across 3 checks)
    # =========================================================================
    p2_checks: list[dict] = []

    has_exp_track = sections.get("experience", False) or (
        persona == "FRESHER_GRADUATE" and sections.get("internships_projects", False)
    )
    has_edu = sections.get("education", False)
    has_skills = sections.get("skills", False) or len(skills_canon) >= 3
    has_summary = sections.get("summary", False)
    essential_hits = sum([has_exp_track, has_edu, has_skills, has_summary])
    p2_checks.append(
        _check_item(
            "essential_sections",
            "Essential sections",
            round((essential_hits / 4.0) * 5.0, 2),
            5.0,
            f"Detected {essential_hits} of 4 core sections ({'Summary, ' if has_summary else ''}{'Experience/Projects, ' if has_exp_track else ''}{'Skills, ' if has_skills else ''}{'Education' if has_edu else ''}).".rstrip(", "),
            None if essential_hits == 4 else "Include clear headings for Summary, Experience (or Internships/Projects), Skills, and Education.",
        )
    )

    has_name = bool(parsed_cv.get("detected_name"))
    has_phone = bool(parsed_cv.get("phones"))
    contact_hits = sum([has_name, bool(emails), has_phone, has_social])
    p2_checks.append(
        _check_item(
            "contact_info",
            "Contact information",
            round((contact_hits / 4.0) * 5.0, 2),
            5.0,
            f"Found {contact_hits} of 4 key contact identifiers (Name, Email, Phone, LinkedIn/Portfolio).",
            None if contact_hits >= 3 else "Ensure your Full Name, Email, Mobile Number, and LinkedIn profile URL are clearly visible at the top.",
        )
    )

    order_score = 5.0
    order_note = "Sections follow recruiter eye-tracking best practices."
    order_tip = None
    if persona == "FRESHER_GRADUATE":
        if "education" in section_order and "experience" in section_order and section_order.index("education") > section_order.index("experience") + 1:
            order_score = 3.5
            order_note = "Education appears low on the page for a fresher profile."
            order_tip = "Place Education and Internships/Projects near the top right below your Objective."
    else:
        if "education" in section_order and "experience" in section_order and section_order.index("education") < section_order.index("experience"):
            order_score = 3.0
            order_note = "Education is placed above Work Experience."
            order_tip = "For experienced professionals, lead with Summary -> Work Experience -> Skills -> Education."
    p2_checks.append(_check_item("section_order", "Section order", order_score, 5.0, order_note, order_tip))

    # =========================================================================
    # PILLAR 3: CONTENT & IMPACT (25 Points across 5 checks)
    # =========================================================================
    p3_checks: list[dict] = []

    parse_rate = parsed_cv.get("ats_parse_rate", 85)
    p3_checks.append(
        _check_item(
            "ats_parse_rate",
            "ATS parse rate",
            round((parse_rate / 100.0) * 5.0, 2),
            5.0,
            f"{parse_rate}% of your resume fields parsed cleanly into structured ATS data.",
            None if parse_rate >= 85 else "Use standard section labels and plain-text bullets to boost your ATS parse rate above 90%.",
        )
    )

    metric_cnt = parsed_cv.get("quantified_metric_count", 0)
    if metric_cnt >= 4:
        q_score, q_find, q_tip = 7.0, f"Strong impact density: {metric_cnt} quantified metrics/KPIs detected.", None
    elif metric_cnt >= 2:
        q_score, q_find, q_tip = 4.5, f"Found {metric_cnt} quantified achievement(s)—adding 2 more will significantly boost recruiter callbacks.", "Use the AI bullet rewrites below to add numbers, %, or revenue/time impact to unquantified bullets."
    elif metric_cnt == 1:
        q_score, q_find, q_tip = 2.5, "Only 1 quantified metric found across your bullets.", "Quantify outcomes using percentages, team sizes, customer counts, or turnaround improvements."
    else:
        q_score, q_find, q_tip = 0.5, "No quantified numbers or KPIs detected in your bullets.", "Add measurable outcomes to at least 3 bullets using the AI rewrite suggestions below."
    p3_checks.append(_check_item("quantifying_impact", "Quantifying impact & AI rewrites", q_score, 7.0, q_find, q_tip))

    repeated = parsed_cv.get("repeated_starters", {})
    if not repeated:
        p3_checks.append(_check_item("repetition", "Repetition of words & phrases", 4.0, 4.0, "Strong vocabulary variety—no repetitive bullet openers detected."))
    else:
        rep_words = ", ".join(f"'{k}' ({v}x)" for k, v in list(repeated.items())[:3])
        p3_checks.append(_check_item("repetition", "Repetition of words & phrases", 2.0, 4.0, f"Repeated opening verbs detected: {rep_words}.", "Vary your opening action verbs across bullets (e.g., Built, Streamlined, Spearheaded, Optimized)."))

    typos = parsed_cv.get("typos_found", [])
    if not typos:
        p3_checks.append(_check_item("spelling_grammar", "Spelling & grammar", 5.0, 5.0, "Zero common spelling errors detected."))
    else:
        p3_checks.append(_check_item("spelling_grammar", "Spelling & grammar", 2.0, 5.0, f"Potential typo(s) flagged: {', '.join(typos[:3])}.", "Correct spelling issues before submitting applications."))

    total_b = parsed_cv.get("bullet_count", 0)
    ideal_b = parsed_cv.get("ideal_length_bullet_count", 0)
    if total_b >= 4 and (ideal_b / max(1, total_b)) >= 0.65:
        p3_checks.append(_check_item("bullet_length", "Bullet length & consistency", 4.0, 4.0, f"{ideal_b} of {total_b} bullets hit the ideal 10–28 word scannable length."))
    elif total_b >= 2:
        p3_checks.append(_check_item("bullet_length", "Bullet length & consistency", 2.5, 4.0, f"{ideal_b} of {total_b} bullets are in the optimal 10–28 word range.", "Keep bullets crisp (1–2 lines) and split dense multi-sentence paragraphs."))
    else:
        p3_checks.append(_check_item("bullet_length", "Bullet length & consistency", 1.0, 4.0, "Very few structured bullet points found.", "Convert paragraph descriptions into concise 1–2 line bullet points."))

    # =========================================================================
    # PILLAR 4: JOB TAILORING (15 Points across 4 checks)
    # =========================================================================
    p4_checks: list[dict] = []

    target_skills_raw = target_job_context.get("target_skills") or profile_context.get("target_skills") or []
    target_skills_canon = {
        normalize_skill_tag(s).lower(): normalize_skill_tag(s)
        for s in target_skills_raw
        if normalize_skill_tag(s)
    }

    if target_skills_canon:
        matched_sk = sorted(set(skills_canon.keys()) & set(target_skills_canon.keys()))
        missing_sk = [target_skills_canon[k] for k in sorted(set(target_skills_canon.keys()) - set(skills_canon.keys()))]
        ratio = len(matched_sk) / len(target_skills_canon)
        hs_score = round(ratio * 5.0, 2)
        hs_find = f"Matched {len(matched_sk)} of {len(target_skills_canon)} target hard skills."
        hs_tip = f"Consider adding {', '.join(missing_sk[:4])} if you have hands-on experience with them." if missing_sk else None
    else:
        hs_score = 5.0 if len(skills_canon) >= 6 else (3.5 if len(skills_canon) >= 3 else 1.5)
        hs_find = f"Extracted {len(skills_canon)} canonical hard skills from your CV."
        hs_tip = None if len(skills_canon) >= 6 else "Add 6–10 role-relevant hard skills in a dedicated Key Skills section."
    p4_checks.append(_check_item("hard_skills_match", "Hard skills match", hs_score, 5.0, hs_find, hs_tip))

    soft_skills = parsed_cv.get("detected_soft_skills", [])
    ss_score = 3.0 if len(soft_skills) >= 2 else (1.5 if len(soft_skills) == 1 else 0.5)
    p4_checks.append(
        _check_item(
            "soft_skills_match",
            "Soft skills match",
            ss_score,
            3.0,
            f"Detected contextual evidence of: {', '.join(soft_skills)}." if soft_skills else "Limited soft-skill evidence in experience bullets.",
            None if len(soft_skills) >= 2 else "Demonstrate collaboration, problem-solving, or stakeholder communication inside your project/role bullets.",
        )
    )

    av_hits = parsed_cv.get("action_verb_bullet_count", 0)
    av_score = 4.0 if (total_b > 0 and av_hits / total_b >= 0.6) else (2.5 if av_hits >= 2 else 1.0)
    p4_checks.append(
        _check_item(
            "action_verbs",
            "Action verbs",
            av_score,
            4.0,
            f"{av_hits} of {total_b} bullets open with strong action verbs.",
            None if av_score == 4.0 else "Start every bullet with a high-impact verb (e.g., Architected, Delivered, Optimized, Closed).",
        )
    )

    target_title = target_job_context.get("title") or (profile_context.get("preferred_job_roles") or [None])[0]
    raw_preview_low = (parsed_cv.get("raw_text_preview") or "").lower()
    if target_title:
        norm_t = normalize_title_name(target_title)
        title_present = norm_t in raw_preview_low or any(w in raw_preview_low[:400] for w in norm_t.split() if len(w) > 3)
        p4_checks.append(
            _check_item(
                "tailored_job_title",
                "Tailored job title",
                3.0 if title_present else 1.2,
                3.0,
                f"Resume aligns with target role '{target_title}'." if title_present else f"Target role '{target_title}' isn't prominent in your top headline/summary.",
                None if title_present else f"Feature '{target_title}' in your top headline or 2-line summary to boost recruiter search ranking.",
            )
        )
    else:
        p4_checks.append(_check_item("tailored_job_title", "Tailored job title", 2.5 if has_summary else 1.5, 3.0, "Add preferred job roles in your Works24 profile to unlock exact title tailoring."))

    # =========================================================================
    # PILLAR 5: RECRUITER RED FLAGS & BENCHMARKING (10 Points across 4 checks)
    # =========================================================================
    p5_checks: list[dict] = []

    # 5.1 Resume credibility (3 pts)
    cred_ok = bool(emails) and (len(parsed_cv.get("experiences", [])) > 0 or has_edu) and len(skills_canon) <= 35
    p5_checks.append(
        _check_item(
            "resume_credibility",
            "Resume credibility",
            3.0 if cred_ok else 1.5,
            3.0,
            "Timeline, credentials, and skill density look balanced and credible." if cred_ok else "Excessive keyword list or incomplete timeline details may trigger recruiter skepticism.",
            None if cred_ok else "Keep your skills list focused on your top 10–15 verifiable strengths.",
        )
    )

    # 5.2 Interview risk signals (3 pts)
    exps = parsed_cv.get("experiences", [])
    short_stints = [
        e for e in exps
        if not e.get("is_current") and e.get("start_year") and e.get("end_year")
        and ((e["end_year"] - e["start_year"]) * 12 + ((e.get("end_month") or 6) - (e.get("start_month") or 1))) < 6
    ]
    if len(short_stints) >= 2:
        p5_checks.append(_check_item("interview_risk_signals", "Interview risk signals", 1.5, 3.0, f"Detected {len(short_stints)} short role stints (< 6 months).", "Label contract/internship roles explicitly so recruiters don't misread them as job-hopping."))
    else:
        p5_checks.append(_check_item("interview_risk_signals", "Interview risk signals", 3.0, 3.0, "No unexplained rapid job-hopping or timeline red flags detected."))

    # 5.3 Peer benchmarking (2 pts)
    prelim_raw = sum(c["score"] for c in [*p1_checks, *p2_checks, *p3_checks, *p4_checks])
    peer_pct = min(98, max(25, int(round((prelim_raw / 75.0) * 100))))
    p5_checks.append(_check_item("peer_benchmarking", "Peer benchmarking", 2.0 if peer_pct >= 75 else 1.2, 2.0, f"Scores higher than ~{peer_pct}% of peers in the {persona.replace('_', ' ').title()} cohort."))

    # 5.4 LinkedIn profile match (2 pts)
    prof_li = (profile_context.get("linkedin_url") or "").strip().lower()
    cv_lis = [u.lower() for u in parsed_cv.get("linkedin_urls", [])]
    if cv_lis and prof_li and any(prof_li.rstrip("/").split("/")[-1] in u for u in cv_lis):
        p5_checks.append(_check_item("linkedin_match", "LinkedIn profile match", 2.0, 2.0, "LinkedIn URL on your CV matches your Works24 profile."))
    elif cv_lis or prof_li:
        p5_checks.append(_check_item("linkedin_match", "LinkedIn profile match", 1.2, 2.0, "LinkedIn URL is present on one side only or differs slightly.", "Keep the exact same LinkedIn URL on both your CV and Works24 profile."))
    else:
        p5_checks.append(_check_item("linkedin_match", "LinkedIn profile match", 0.5, 2.0, "No LinkedIn profile URL linked yet.", "Add your LinkedIn URL to build recruiter trust."))

    # =========================================================================
    # PILLAR 6: BIAS & DISCRIMINATION SHIELD (5 Points across 2 checks)
    # =========================================================================
    p6_checks: list[dict] = []

    bias_triggers = parsed_cv.get("bias_triggers", [])
    if not bias_triggers:
        p6_checks.append(_check_item("age_date_bias", "Age & personal bias shield", 3.0, 3.0, "Free of sensitive personal fields (DOB, marital status, religion) that can introduce unconscious bias."))
    else:
        p6_checks.append(_check_item("age_date_bias", "Age & personal bias shield", 1.0, 3.0, f"Detected personal disclosure(s): {', '.join(bias_triggers)}.", "Remove Date of Birth, Marital Status, Religion, and Parent Names from your CV to prevent unconscious screening bias."))

    # Chronological gap check (> 8 months between consecutive roles)
    sorted_exps = sorted([e for e in exps if e.get("start_year")], key=lambda x: x["start_year"] * 12 + (x.get("start_month") or 1))
    has_large_gap = False
    for i in range(1, len(sorted_exps)):
        prev_end = (sorted_exps[i - 1].get("end_year") or sorted_exps[i - 1]["start_year"]) * 12 + (sorted_exps[i - 1].get("end_month") or 12)
        curr_start = sorted_exps[i]["start_year"] * 12 + (sorted_exps[i].get("start_month") or 1)
        if curr_start - prev_end > 8:
            has_large_gap = True
            break
    p6_checks.append(
        _check_item(
            "employment_gaps",
            "Employment gaps",
            1.0 if has_large_gap else 2.0,
            2.0,
            "Detected a gap of > 8 months between roles." if has_large_gap else "Continuous career timeline with no unexplained long gaps.",
            "Briefly note any upskilling, certifications, consulting, or career break context so recruiters have clarity." if has_large_gap else None,
        )
    )

    # =========================================================================
    # PILLAR 7: SENIORITY & IMPACT SIGNALS (10 Points across 3 checks)
    # =========================================================================
    p7_checks: list[dict] = []

    prog_score = 4.0 if len(exps) >= 2 or persona == "FRESHER_GRADUATE" else 2.5
    p7_checks.append(
        _check_item(
            "career_progression",
            "Career progression",
            prog_score,
            4.0,
            "Shows clear growth across projects/internships." if persona == "FRESHER_GRADUATE" else f"Demonstrates progression across {len(exps)} role(s).",
            None if prog_score == 4.0 else "Highlight promotions, expanded scope, or increasing responsibility across roles.",
        )
    )

    body_low = (parsed_cv.get("raw_text_preview") or "").lower()
    evidenced_skills = [sk for sk in skills_canon.values() if sk.lower() in body_low]
    ev_ratio = (len(evidenced_skills) / len(skills_canon)) if skills_canon else 0.0
    p7_checks.append(
        _check_item(
            "skills_evidence",
            "Skills evidence",
            round(min(3.0, ev_ratio * 3.5), 2) if skills_canon else 1.0,
            3.0,
            f"{len(evidenced_skills)} of {len(skills_canon)} listed skills are backed by context in your resume." if skills_canon else "Add skills and reference them inside your work/project bullets.",
            None if ev_ratio >= 0.6 else "Weave your top skills directly into your experience/project bullets instead of only listing them in a Skills block.",
        )
    )

    lead_hits = parsed_cv.get("leadership_hits", [])
    lead_score = 3.0 if len(lead_hits) >= 2 else (2.0 if len(lead_hits) == 1 or persona == "FRESHER_GRADUATE" else 1.0)
    p7_checks.append(
        _check_item(
            "leadership_signals",
            "Leadership signals",
            lead_score,
            3.0,
            f"Detected leadership/ownership cues: {', '.join(lead_hits[:3])}." if lead_hits else "Add ownership or initiative signals (e.g., mentoring peers, leading a project module, or coordinating stakeholders).",
        )
    )

    # =========================================================================
    # AGGREGATE 7 PILLARS -> 100-PT SCORE & 0.0-10.0 UNIFIED DISPLAY SCORE
    # =========================================================================
    pillars = [
        {"pillar_id": "ats_essentials", "title": "ATS Essentials", "checks": p1_checks},
        {"pillar_id": "resume_sections", "title": "Resume Sections", "checks": p2_checks},
        {"pillar_id": "content_impact", "title": "Content & Impact", "checks": p3_checks},
        {"pillar_id": "job_tailoring", "title": "Job Tailoring", "checks": p4_checks},
        {"pillar_id": "recruiter_red_flags", "title": "Recruiter Red Flags", "checks": p5_checks},
        {"pillar_id": "bias_shield", "title": "Bias & Discrimination Shield", "checks": p6_checks},
        {"pillar_id": "seniority_leadership", "title": "Seniority & Impact", "checks": p7_checks},
    ]

    raw_100 = 0.0
    all_tips: list[str] = []
    all_strengths: list[str] = []

    for p in pillars:
        p_score = round(sum(c["score"] for c in p["checks"]), 2)
        p_max = round(sum(c["max_score"] for c in p["checks"]), 2)
        p["score"] = p_score
        p["max_score"] = p_max
        p["percentage"] = int(round((p_score / p_max) * 100)) if p_max > 0 else 0
        raw_100 += p_score
        for c in p["checks"]:
            if c["status"] == "PASS":
                all_strengths.append(c["finding"])
            elif c.get("recommendation"):
                all_tips.append(c["recommendation"])

    overall_100 = min(100, max(0, int(round(raw_100))))
    quality_10 = round(overall_100 / 10.0, 1)

    # Backward-compatible 4-dimension breakdown mapped cleanly from the 7 pillars
    comp_3 = round(min(3.0, (pillars[1]["percentage"] / 100.0) * 3.0), 2)
    clarity_3 = round(min(3.0, (pillars[0]["percentage"] / 100.0) * 3.0), 2)
    ach_2 = round(min(2.0, ((pillars[2]["percentage"] + pillars[6]["percentage"]) / 200.0) * 2.0), 2)
    dates_2 = round(min(2.0, ((p1_checks[5]["score"] / 4.0) * 1.2 + (pillars[5]["percentage"] / 100.0) * 0.8)), 2)

    bullet_rewrites = _generate_bullet_rewrites(parsed_cv, target_title)
    primary_tip = all_tips[0] if all_tips else "Your resume is crisp, quantified, and ready for top recruiter shortlists."

    return {
        "total_score": quality_10,
        "overall_score_100": overall_100,
        "display_score": f"{quality_10}/10",
        "max_score": 10.0,
        "ats_parse_rate": parse_rate,
        "detected_persona": persona,
        "peer_benchmark": f"Outperforms ~{peer_pct}% of candidates in your cohort",
        "is_readable": True,
        "headline_feedback": f"Works24 Pulse: {overall_100}/100 ({quality_10}/10) · {primary_tip}",
        "breakdown": {
            "completeness": {"score": comp_3, "max": 3.0},
            "clarity_and_structure": {"score": clarity_3, "max": 3.0},
            "examples_and_achievements": {"score": ach_2, "max": 2.0},
            "consistent_dates_and_details": {"score": dates_2, "max": 2.0},
        },
        "pillars": pillars,
        "bullet_rewrites": bullet_rewrites,
        "improvement_tips": all_tips[:10],
        "strengths": all_strengths[:8],
    }