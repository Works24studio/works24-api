import re
from app.platform.modules.cv_intelligence.parser import ACTION_VERBS, METRIC_REGEX
from app.shared.intelligence.normalizers import normalize_skill_tag, normalize_title_name

UNPROFESSIONAL_EMAIL_TOKENS = (
    "cool", "sexy", "hot", "king", "queen", "prince", "princess", "rockstar",
    "ninja", "devil", "angel", "lover", "boy", "girl", "swag", "crazy", "boss",
)

GENERIC_FILENAMES = {
    "resume", "cv", "document", "document1", "untitled", "new", "final", "myresume", "mycv",
}

CONCRETE_EVIDENCE_PATTERNS = re.compile(
    r"\b(?:introduced|implemented|resolved|established|standardized|launched|created|built|"
    r"redesigned|automated|streamlined|overhauled|trained|mentored|audited|reconciled|"
    r"checklist|sop|playbook|process|workflow|escalation|recurring|template|guideline|"
    r"compliance|protocol|turnaround|bottleneck|backlog|handover|onboarded)\b",
    re.IGNORECASE,
)

VAGUE_PHRASE_PATTERNS = re.compile(
    r"\b(?:hardworking|team player|self[- ]motivated|results[- ]driven|go[- ]getter|"
    r"dynamic professional|responsible for various|duties included|assisted with various|"
    r"worked on multiple|synergy|detail[- ]oriented)\b",
    re.IGNORECASE,
)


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


def _infer_domain_outcome_suggestion(bullet_text: str) -> tuple[str, str]:
    """
    Infers the domain context of a specific bullet (sales, finance, healthcare, operations,
    education, customer support, HR, or general project delivery) so every rewrite and
    mistake diagnosis is specific to THAT line—never a repeated generic template.
    """
    low = bullet_text.lower()
    if any(k in low for k in ("sales", "revenue", "client", "lead", "deal", "account", "quota", "b2b", "b2c", "conversion")):
        return (
            "resulting in [X%] higher client conversion and [₹/$ amount] in closed business.",
            "Missing commercial impact: add deal volume, conversion %, or revenue generated.",
        )
    if any(k in low for k in ("finance", "audit", "tax", "invoice", "budget", "ledger", "reconcil", "compliance", "gst", "accounting")):
        return (
            "maintaining 100% audit compliance and shortening month-end closing by [X] days.",
            "Missing financial precision: specify portfolio/ledger scale, accuracy rate, or time saved.",
        )
    if any(k in low for k in ("patient", "clinical", "hospital", "care", "ward", "diagnos", "pharma", "nursing", "medical")):
        return (
            "supporting [N+] patients per shift while maintaining [X%] care-protocol adherence.",
            "Missing clinical/service scale: quantify patient volume, turnaround speed, or safety compliance.",
        )
    if any(k in low for k in ("supply", "inventory", "logistics", "vendor", "procurement", "warehouse", "dispatch", "operations", "process")):
        return (
            "cutting fulfillment delays by [X%] and reducing recurring operational bottlenecks across [N] workflows.",
            "Missing operational KPI: add turnaround reduction %, order volume, or cost savings.",
        )
    if any(k in low for k in ("customer", "support", "ticket", "query", "escalat", "service", "satisfaction", "retention")):
        return (
            "resolving [N+] inquiries weekly with a [X%] satisfaction rating and faster first-response times.",
            "Missing service benchmark: include ticket/call volume, CSAT %, or resolution speed.",
        )
    if any(k in low for k in ("recruit", "hiring", "interview", "onboard", "hr", "talent", "employee", "payroll")):
        return (
            "closing [N] hires within target timelines and improving new-hire retention by [X%].",
            "Missing people/hiring metric: specify roles closed, time-to-hire reduction, or headcount supported.",
        )
    if any(k in low for k in ("teach", "student", "curriculum", "training", "workshop", "class", "lecture", "research")):
        return (
            "improving learner assessment scores by [X%] across cohorts of [N+] participants.",
            "Missing educational outcome: specify cohort size, completion rate, or assessment gains.",
        )
    return (
        "improving delivery efficiency by [X%] and meeting 100% of stakeholder quality targets.",
        "Missing measurable result: add the volume handled, time saved, or quality improvement achieved.",
    )


def _generate_bullet_rewrites(parsed_cv: dict, target_role: str | None) -> list[dict]:
    """
    Produces distinct, line-specific mistake diagnoses and closed-loop rewrites
    tailored to each weak bullet in the candidate's actual resume.
    """
    if parsed_cv.get("llm_bullet_rewrites"):
        normalized_llm = []
        for idx, item in enumerate(parsed_cv["llm_bullet_rewrites"]):
            normalized_llm.append(
                {
                    "item_number": idx + 1,
                    "original_bullet": item.get("original_bullet", ""),
                    "mistake_identified": item.get("mistake_identified") or item.get("reason", ""),
                    "improved_bullet": item.get("improved_bullet", ""),
                    "reason": item.get("reason", ""),
                }
            )
        return normalized_llm

    rewrites: list[dict] = []
    seen_bullets: set[str] = set()
    role_suffix = f" for {target_role} objectives" if target_role else ""

    for idx, raw_b in enumerate(parsed_cv.get("weak_bullets", [])[:5]):
        cleaned = raw_b.strip().rstrip(".")
        if not cleaned or cleaned.lower() in seen_bullets:
            continue
        seen_bullets.add(cleaned.lower())

        low = cleaned.lower()
        words = cleaned.split()
        first_word = words[0].strip(".,;:()") if words else ""
        domain_tail, domain_gap = _infer_domain_outcome_suggestion(cleaned)

        if low.startswith("responsible for "):
            core = cleaned[16:].strip()
            core_cap = core[0].upper() + core[1:] if core else core
            mistake = (
                f"Passive opener ('Responsible for') lists a duty rather than ownership; "
                f"{domain_gap[0].lower() + domain_gap[1:]}"
            )
            improved = f"Spearheaded {core}, {domain_tail}"
            reason = (
                f"Replaced passive 'Responsible for' with 'Spearheaded' and closed the outcome gap "
                f"on '{core_cap[:45]}...'."
            )
        elif low.startswith(
            ("worked on ", "helped with ", "assisted with ", "involved in ", "participated in ", "was part of ")
        ):
            core = re.sub(
                r"^(?:worked on|helped with|assisted with|involved in|participated in|was part of)\s+",
                "",
                cleaned,
                flags=re.IGNORECASE,
            ).strip()
            mistake = (
                f"Weak contributor phrasing ('{first_word}...') hides your direct ownership; "
                f"{domain_gap[0].lower() + domain_gap[1:]}"
            )
            improved = f"Executed {core}{role_suffix}, {domain_tail}"
            reason = "Converted passive team participation into direct execution with a clear, measurable result."
        elif low.startswith("handled "):
            core = cleaned[8:].strip()
            mistake = (
                f"Vague verb ('Handled') does not show how you improved '{core[:40]}'; "
                f"{domain_gap[0].lower() + domain_gap[1:]}"
            )
            improved = f"Streamlined {core}, {domain_tail}"
            reason = "Upgraded 'Handled' to 'Streamlined' and paired your specific task with a concrete outcome."
        elif len(words) < 7:
            mistake = f"Too brief ({len(words)} words): '{cleaned}' lacks context on scope, tools/methods, and result."
            improved = f"Managed {cleaned[0].lower() + cleaned[1:]} across daily operations, {domain_tail}"
            reason = "Expanded a fragmented phrase into a complete, recruiter-scannable achievement statement."
        elif len(words) > 34:
            trimmed = " ".join(words[:22]).rstrip(",;")
            mistake = (
                f"Overly dense line ({len(words)} words): recruiters scan 1–2 line bullets; "
                "long blocks bury your key impact."
            )
            improved = f"{trimmed}, {domain_tail}"
            reason = "Tightened word count for rapid recruiter scanning while keeping the measurable takeaway crisp."
        elif first_word.lower() not in ACTION_VERBS:
            mistake = f"Starts with '{first_word}' instead of an action verb, and lacks a measurable result."
            body_lower = cleaned[0].lower() + cleaned[1:] if cleaned else cleaned
            improved = f"Coordinated {body_lower}, {domain_tail}"
            reason = f"Led with a strong action verb ('Coordinated') and closed the missing result metric."
        else:
            mistake = f"Strong opener ('{first_word}'), but {domain_gap[0].lower() + domain_gap[1:]}"
            improved = f"{cleaned}, {domain_tail}"
            reason = f"Kept your strong '{first_word}' opener intact and closed the missing outcome metric."

        rewrites.append(
            {
                "item_number": idx + 1,
                "original_bullet": raw_b,
                "mistake_identified": mistake,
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
    Proposed Works24 CV Quality Score (5 Categories · 100 Points -> 0.0-10.0 Scale):
      1. Evidence of work:               35 pts (numerical + concrete non-numerical outcomes)
      2. Experience, projects & skills:  25 pts (internships/projects/volunteering for freshers)
      3. Clarity and readability:        20 pts (scannable sections, concise bullets, consistent dates)
      4. Essential information:          10 pts (name, usable contact, experience/education context)
      5. File readability:               10 pts (clean text extraction & section ordering)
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
            "peer_benchmark": "Upload a text-selectable PDF or DOCX to score your CV.",
            "is_readable": False,
            "headline_feedback": "We couldn’t read enough of your CV to score it",
            "raw_text_preview": parsed_cv.get("raw_text_preview") or "",
            "breakdown": {
                "completeness": {"score": 0.0, "max": 3.0, "status": "UNREADABLE"},
                "clarity_and_structure": {"score": 0.0, "max": 3.0, "status": "UNREADABLE"},
                "examples_and_achievements": {"score": 0.0, "max": 2.0, "status": "UNREADABLE"},
                "consistent_dates_and_details": {"score": 0.0, "max": 2.0, "status": "UNREADABLE"},
            },
            "pillars": [],
            "bullet_rewrites": [],
            "improvement_tips": [
                "Preview the extracted text below. Export your CV from Word, Google Docs, or Design Your CV as a text-selectable PDF or DOCX."
            ],
            "strengths": [],
        }

    total_exp_months = int(profile_context.get("total_experience_months") or 0)
    persona = _detect_persona(parsed_cv, experience_mode, total_exp_months)
    sections = parsed_cv.get("sections_present", {})
    section_order = parsed_cv.get("section_order", [])
    bullets = parsed_cv.get("bullet_lines", [])
    total_b = parsed_cv.get("bullet_count", len(bullets))
    raw_preview = parsed_cv.get("raw_text_preview") or ""
    raw_preview_low = raw_preview.lower()

    skills_canon = {
        normalize_skill_tag(s).lower(): normalize_skill_tag(s)
        for s in parsed_cv.get("extracted_skills", [])
        if normalize_skill_tag(s)
    }
    target_title = target_job_context.get("title") or (profile_context.get("preferred_job_roles") or [None])[0]

    # =========================================================================
    # CATEGORY 1: EVIDENCE OF WORK (35 Points)
    # Accepts both numbers AND concrete non-numerical evidence
    # =========================================================================
    metric_cnt = parsed_cv.get("quantified_metric_count", 0)
    action_hits = parsed_cv.get("action_verb_bullet_count", 0)
    non_num_evidence_hits = sum(1 for b in bullets if CONCRETE_EVIDENCE_PATTERNS.search(b))
    ownership_hits = len(parsed_cv.get("leadership_hits", []))

    # 1.1 Quantified & non-numerical outcomes (20 pts)
    combined_outcomes = metric_cnt * 1.5 + non_num_evidence_hits * 1.0
    if combined_outcomes >= 5:
        out_score, out_find, out_tip = (
            20.0,
            f"Strong evidence of work: {metric_cnt} quantified metric(s) and {non_num_evidence_hits} concrete operational outcome(s).",
            None,
        )
    elif combined_outcomes >= 2.5:
        out_score, out_find, out_tip = (
            13.5,
            f"Found {metric_cnt} quantified result(s) and {non_num_evidence_hits} concrete outcome statement(s).",
            "Add 2 more specific outcomes—either numbers (%, count, revenue) or concrete improvements you introduced (e.g., checklists, SOPs, resolved escalations).",
        )
    elif combined_outcomes >= 1:
        out_score, out_find, out_tip = (
            7.5,
            "Limited concrete evidence found across your work or project bullets.",
            "Show what changed because of your work using the line-by-line suggestions below.",
        )
    else:
        out_score, out_find, out_tip = (
            2.0,
            "No measurable or concrete non-numerical outcomes detected.",
            "Replace duty statements with specific actions and results (numbers or concrete improvements introduced).",
        )

    # 1.2 Specific actions & ownership (15 pts)
    av_ratio = (action_hits / max(1, total_b)) if total_b > 0 else 0.0
    if av_ratio >= 0.6 and (total_b >= 3 or ownership_hits >= 1):
        act_score, act_find, act_tip = (
            15.0,
            f"{action_hits} of {total_b} bullets open with strong action verbs showing clear ownership.",
            None,
        )
    elif action_hits >= 2 or ownership_hits >= 1:
        act_score, act_find, act_tip = (
            10.0,
            f"{action_hits} of {total_b} bullets show strong action ownership.",
            "Start bullets with clear ownership verbs (e.g., Resolved, Introduced, Managed, Delivered) instead of 'Responsible for' or 'Helped with'.",
        )
    else:
        act_score, act_find, act_tip = (
            4.5,
            "Bullets rely mostly on passive or duty-based phrasing.",
            "Rewrite bullets to clearly state what you personally owned and delivered.",
        )

    p1_checks = [
        _check_item("evidence_outcomes", "Outcomes & concrete evidence", out_score, 20.0, out_find, out_tip),
        _check_item("evidence_ownership", "Specific actions & ownership", act_score, 15.0, act_find, act_tip),
    ]

    # =========================================================================
    # CATEGORY 2: EXPERIENCE, PROJECTS, AND SKILLS (25 Points)
    # Evaluates internships, projects, volunteering, or practical training for freshers
    # =========================================================================
    has_exp = sections.get("experience", False) or len(parsed_cv.get("experiences", [])) > 0
    has_proj_or_intern = sections.get("internships_projects", False) or any(
        w in raw_preview_low for w in ("internship", "project", "volunteer", "volunteering", "training", "capstone")
    )

    if persona == "FRESHER_GRADUATE":
        if has_proj_or_intern or has_exp:
            exp_score, exp_find, exp_tip = (
                15.0,
                "Includes practical experience (internships, projects, volunteering, or training).",
                None,
            )
        else:
            exp_score, exp_find, exp_tip = (
                5.0,
                "No internships, projects, volunteering, or practical training detected.",
                "Add internships, academic/personal projects, volunteering, or practical training to show how you apply your skills.",
            )
    else:
        if has_exp and has_proj_or_intern:
            exp_score, exp_find, exp_tip = (
                15.0,
                "Clear work experience complemented by projects or training.",
                None,
            )
        elif has_exp:
            exp_score, exp_find, exp_tip = (
                13.0,
                "Clear work experience section detected.",
                None,
            )
        elif has_proj_or_intern:
            exp_score, exp_find, exp_tip = (
                9.5,
                "Found projects/internships but no dedicated Work Experience section.",
                "Add your roles under a clearly labeled Experience section with dates.",
            )
        else:
            exp_score, exp_find, exp_tip = (
                4.0,
                "No structured experience or project descriptions detected.",
                "Add clear descriptions of what you did in your roles, internships, or projects.",
            )

    evidenced_skills = [sk for sk in skills_canon.values() if sk.lower() in raw_preview_low]
    if len(skills_canon) >= 5 and len(evidenced_skills) >= 2:
        sk_score, sk_find, sk_tip = (
            10.0,
            f"Found {len(skills_canon)} skills, with {len(evidenced_skills)} reinforced inside your work/project descriptions.",
            None,
        )
    elif len(skills_canon) >= 3:
        sk_score, sk_find, sk_tip = (
            7.0,
            f"Found {len(skills_canon)} listed skills.",
            "Weave your top skills directly into your experience or project bullets to show how you applied them.",
        )
    else:
        sk_score, sk_find, sk_tip = (
            3.0,
            "Very few structured skills detected.",
            "Add 6–10 role-relevant skills and show where you used them.",
        )

    p2_checks = [
        _check_item("exp_projects_depth", "Experience & projects context", exp_score, 15.0, exp_find, exp_tip),
        _check_item("applied_skills", "Applied skills & evidence", sk_score, 10.0, sk_find, sk_tip),
    ]

    # =========================================================================
    # CATEGORY 3: CLARITY AND READABILITY (20 Points)
    # Easy-to-scan sections, concise bullets, consistent dates, no vague fluff
    # =========================================================================
    ideal_b = parsed_cv.get("ideal_length_bullet_count", 0)
    if total_b >= 4 and (ideal_b / max(1, total_b)) >= 0.6:
        bul_score, bul_find, bul_tip = (
            7.0,
            f"{ideal_b} of {total_b} bullets are concise and easy to scan (10–28 words).",
            None,
        )
    elif total_b >= 2:
        bul_score, bul_find, bul_tip = (
            4.5,
            f"{ideal_b} of {total_b} bullets hit the ideal scannable length.",
            "Trim long paragraphs into crisp 1–2 line bullets for faster recruiter scanning.",
        )
    else:
        bul_score, bul_find, bul_tip = (
            2.0,
            "Few structured bullet points found.",
            "Convert paragraph blocks into short, scannable bullet points.",
        )

    my_cnt = parsed_cv.get("month_year_date_count", 0)
    num_cnt = parsed_cv.get("numeric_date_count", 0)
    yr_only_cnt = parsed_cv.get("year_only_range_count", 0)
    styles_used = sum(1 for c in (my_cnt, num_cnt, yr_only_cnt) if c > 0)
    if styles_used == 1 and (my_cnt >= 2 or num_cnt >= 2):
        date_score, date_find, date_tip = (
            6.0,
            "Consistent Month + Year date formatting across your timeline.",
            None,
        )
    elif parsed_cv.get("date_ranges"):
        date_score, date_find, date_tip = (
            3.5,
            "Dates detected, though formatting varies or uses year-only ranges.",
            "Standardize every date range to 'MMM YYYY – MMM YYYY' (e.g., Aug 2023 – Present).",
        )
    else:
        date_score, date_find, date_tip = (
            1.5,
            "Few or no date ranges detected.",
            "Add clear start and end dates to each role, internship, and qualification.",
        )

    repeated = parsed_cv.get("repeated_starters", {})
    vague_hits = VAGUE_PHRASE_PATTERNS.findall(raw_preview)
    typos = parsed_cv.get("typos_found", [])
    clarity_deduction = (2.0 if repeated else 0.0) + (1.5 if len(vague_hits) >= 2 else 0.0) + (2.0 if typos else 0.0)
    wording_score = max(1.0, round(7.0 - clarity_deduction, 2))
    wording_issues = []
    if repeated:
        wording_issues.append(f"repeated openers ({', '.join(list(repeated.keys())[:2])})")
    if len(vague_hits) >= 2:
        wording_issues.append("vague/buzzword phrases")
    if typos:
        wording_issues.append(f"possible typos ({', '.join(typos[:2])})")

    p3_checks = [
        _check_item("concise_bullets", "Easy-to-scan sections & concise bullets", bul_score, 7.0, bul_find, bul_tip),
        _check_item("consistent_dates", "Consistent dates", date_score, 6.0, date_find, date_tip),
        _check_item(
            "clear_wording",
            "Clear wording (low repetition & fluff)",
            wording_score,
            7.0,
            "Clear, direct wording with minimal repetition." if not wording_issues else f"Issues noted: {'; '.join(wording_issues)}.",
            None if not wording_issues else "Replace repeated keywords and vague claims with specific, plain wording.",
        ),
    ]

    # =========================================================================
    # CATEGORY 4: ESSENTIAL INFORMATION (10 Points)
    # Name, usable contact method, and context for experience or education
    # =========================================================================
    has_name = bool(parsed_cv.get("detected_name"))
    emails = parsed_cv.get("emails", [])
    phones = parsed_cv.get("phones", [])
    has_contact = bool(emails or phones)
    has_edu = sections.get("education", False) or len(parsed_cv.get("educations", [])) > 0
    has_bg_context = has_exp or has_edu or has_proj_or_intern

    ess_score = (4.0 if has_name else 0.0) + (3.0 if has_contact else 0.0) + (3.0 if has_bg_context else 0.0)
    missing_ess = []
    if not has_name:
        missing_ess.append("full name")
    if not has_contact:
        missing_ess.append("usable email or phone")
    if not has_bg_context:
        missing_ess.append("experience or education context")

    p4_checks = [
        _check_item(
            "essential_information",
            "Name, usable contact & background context",
            ess_score,
            10.0,
            "All essential identity, contact, and background details detected." if not missing_ess else f"Missing: {', '.join(missing_ess)}.",
            None if not missing_ess else f"Add your {', '.join(missing_ess)} clearly at the top of your CV.",
        )
    ]

    # =========================================================================
    # CATEGORY 5: FILE READABILITY (10 Points)
    # Text extraction in correct order & section association
    # =========================================================================
    parse_rate = parsed_cv.get("ats_parse_rate", 85)
    tables = parsed_cv.get("table_count", 0)
    trapped = parsed_cv.get("links_trapped_in_header", False)
    file_score = round((parse_rate / 100.0) * 10.0, 2)
    if trapped:
        file_score = max(0.0, round(file_score - 1.5, 2))
    if tables > 3:
        file_score = max(0.0, round(file_score - 1.5, 2))

    file_notes = []
    if trapped:
        file_notes.append("contact info inside header/footer")
    if tables > 3:
        file_notes.append(f"{tables} complex layout tables")
    if len(section_order) < 2:
        file_notes.append("unclear section headers")

    p5_checks = [
        _check_item(
            "file_readability",
            "Text extraction & section association",
            file_score,
            10.0,
            f"{parse_rate}% of document text extracted in readable order." if not file_notes else f"{parse_rate}% extracted; noted {', '.join(file_notes)}.",
            None if file_score >= 8.0 else "Use a clean single-column layout with standard section headings and keep contact details in the main body.",
        )
    ]

    # =========================================================================
    # AGGREGATE 5 CATEGORIES -> 100-PT SCORE & 0.0-10.0 UNIFIED DISPLAY SCORE
    # =========================================================================
    pillars = [
        {"pillar_id": "evidence_of_work", "title": "Evidence of work", "checks": p1_checks},
        {"pillar_id": "experience_projects_skills", "title": "Experience, projects, and skills", "checks": p2_checks},
        {"pillar_id": "clarity_readability", "title": "Clarity and readability", "checks": p3_checks},
        {"pillar_id": "essential_information", "title": "Essential information", "checks": p4_checks},
        {"pillar_id": "file_readability", "title": "File readability", "checks": p5_checks},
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

    comp_3 = round(min(3.0, (ess_score / 10.0) * 3.0), 2)
    clarity_3 = round(min(3.0, (pillars[2]["percentage"] / 100.0) * 3.0), 2)
    ach_2 = round(min(2.0, (pillars[0]["percentage"] / 100.0) * 2.0), 2)
    dates_2 = round(min(2.0, (file_score / 10.0) * 2.0), 2)

    bullet_rewrites = _generate_bullet_rewrites(parsed_cv, target_title)
    primary_tip = all_tips[0] if all_tips else "Your CV is clear, well-evidenced, and easy to read."

    return {
        "total_score": quality_10,
        "overall_score_100": overall_100,
        "display_score": f"{quality_10}/10",
        "max_score": 10.0,
        "ats_parse_rate": parse_rate,
        "detected_persona": persona,
        "peer_benchmark": f"Works24 CV Quality Score: {overall_100}/100",
        "is_readable": True,
        "headline_feedback": f"Works24 CV Quality Score: {overall_100}/100 ({quality_10}/10) · {primary_tip}",
        "raw_text_preview": raw_preview,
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