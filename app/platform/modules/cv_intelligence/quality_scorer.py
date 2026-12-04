def score_cv_quality(parsed_cv: dict, experience_mode: str = "EXPERIENCED") -> dict:
    """
    Scores CV quality out of 10:
      - Completeness (3.0)
      - Clarity & Structure (3.0)
      - Examples or Achievements (2.0)
      - Consistent Dates & Details (2.0)
    Counts projects, internships, and coursework for freshers.
    """
    if not parsed_cv.get("is_readable", False):
        return {
            "total_score": 0.0,
            "max_score": 10.0,
            "is_readable": False,
            "headline_feedback": "Couldn’t verify — your PDF appears to be scanned or image-only. Upload a text-based PDF or DOCX.",
            "breakdown": {
                "completeness": {"score": 0.0, "max": 3.0, "status": "UNREADABLE"},
                "clarity_and_structure": {"score": 0.0, "max": 3.0, "status": "UNREADABLE"},
                "examples_and_achievements": {"score": 0.0, "max": 2.0, "status": "UNREADABLE"},
                "consistent_dates_and_details": {"score": 0.0, "max": 2.0, "status": "UNREADABLE"},
            },
            "improvement_tips": [
                "Export your resume directly as a selectable-text PDF or DOCX instead of a scanned image."
            ],
            "strengths": [],
        }

    sections = parsed_cv.get("sections_present", {})
    tips: list[str] = []
    strengths: list[str] = []

    # ---------------------------------------------------------
    # 1. COMPLETENESS (3.0 pts)
    # ---------------------------------------------------------
    comp_score = 0.0
    has_name = bool(parsed_cv.get("detected_name"))
    has_email = bool(parsed_cv.get("emails"))
    has_phone = bool(parsed_cv.get("phones"))

    if has_name and has_email and has_phone:
        comp_score += 1.0
        strengths.append("Contact details (name, email, phone) are clearly readable in the document body.")
    elif has_email or has_phone:
        comp_score += 0.5
        tips.append("Include your full name, email address, and mobile number at the top of your CV.")
    else:
        tips.append("Add your email address and mobile number in plain text (avoid putting them inside images or headers).")

    has_exp_or_fresher_work = (
        sections.get("experience", False)
        or (experience_mode == "FRESHER" and sections.get("internships_projects", False))
    )
    has_edu = sections.get("education", False)
    has_skills = sections.get("skills", False) or len(parsed_cv.get("extracted_skills", [])) >= 3

    core_count = sum([has_exp_or_fresher_work, has_edu, has_skills])
    comp_score += round((core_count / 3.0) * 1.5, 2)

    if not has_exp_or_fresher_work:
        if experience_mode == "FRESHER":
            tips.append("Add an Internships, Projects, or Coursework section to demonstrate hands-on experience.")
        else:
            tips.append("Add a clearly labeled Work Experience section with your roles and responsibilities.")
    if not has_edu:
        tips.append("Include an Education section listing your qualification, institution, and graduation year.")
    if not has_skills:
        tips.append("Add a dedicated Key Skills section so recruiters and ATS filters can match your profile.")

    if sections.get("summary") or parsed_cv.get("linkedin_urls") or parsed_cv.get("portfolio_urls"):
        comp_score += 0.5
    else:
        tips.append("Add a 2-line Professional Summary or a LinkedIn/GitHub link at the top of your CV.")

    comp_score = min(3.0, round(comp_score, 2))

    # ---------------------------------------------------------
    # 2. CLARITY & STRUCTURE (3.0 pts)
    # ---------------------------------------------------------
    clarity_score = 0.0
    word_count = parsed_cv.get("word_count", 0)
    page_count = parsed_cv.get("page_count", 1)
    table_count = parsed_cv.get("table_count", 0)

    # Ideal length & ATS clean layout
    if 150 <= word_count <= 1100 and page_count <= 2 and table_count <= 2:
        clarity_score += 1.2
        strengths.append("Clean, ATS-friendly layout and concise page length.")
    elif word_count < 150:
        clarity_score += 0.5
        tips.append("Your CV is very brief — expand on your responsibilities, tools used, and project outcomes.")
    else:
        clarity_score += 0.7
        if page_count > 2:
            tips.append("Trim your CV to 1–2 pages so recruiters can scan your strongest qualifications quickly.")
        if table_count > 2:
            tips.append("Reduce complex multi-column tables so ATS parsers read your text in the right order.")

    # Standard section headings
    recognized_header_count = sum(1 for v in sections.values() if v)
    if recognized_header_count >= 3:
        clarity_score += 0.8
    else:
        clarity_score += 0.3
        tips.append("Use standard section headings (Experience, Education, Skills, Projects) for better ATS readability.")

    # Bullet points & strong action verbs
    bullet_count = parsed_cv.get("bullet_count", 0)
    action_hits = parsed_cv.get("action_verb_bullet_count", 0)
    if bullet_count >= 4 and action_hits >= 2:
        clarity_score += 1.0
        strengths.append("Uses structured bullet points starting with strong action verbs.")
    elif bullet_count >= 2:
        clarity_score += 0.6
        tips.append("Start role and project bullets with strong action verbs (e.g., Built, Led, Reduced, Automated).")
    else:
        clarity_score += 0.2
        tips.append("Break long paragraphs into concise bullet points highlighting what you delivered.")

    clarity_score = min(3.0, round(clarity_score, 2))

    # ---------------------------------------------------------
    # 3. EXAMPLES OR ACHIEVEMENTS (2.0 pts)
    # ---------------------------------------------------------
    metric_count = parsed_cv.get("quantified_metric_count", 0)
    if metric_count >= 3:
        ach_score = 2.0
        strengths.append(f"Strong measurable impact ({metric_count} quantified achievements detected).")
    elif metric_count >= 1:
        ach_score = 1.2
        tips.append("Add 1–2 more measurable achievements (e.g., 'Reduced turnaround time by 25%' or 'Managed 15+ client accounts').")
    else:
        ach_score = 0.0
        if experience_mode == "FRESHER":
            tips.append("Add the results of one or two projects, internships, or coursework outcomes using numbers or metrics.")
        else:
            tips.append("Include a measurable achievement in your latest role using numbers, percentages, or scale.")

    # ---------------------------------------------------------
    # 4. CONSISTENT DATES & DETAILS (2.0 pts)
    # ---------------------------------------------------------
    date_ranges = parsed_cv.get("date_ranges", [])
    month_year_count = parsed_cv.get("month_year_date_count", 0)
    date_score = 0.0

    if len(date_ranges) >= 2 and month_year_count >= 2:
        date_score = 2.0
        strengths.append("Consistent Month + Year timelines across roles and education.")
    elif len(date_ranges) >= 1:
        date_score = 1.2
        if month_year_count < 2:
            tips.append("Include both Month and Year (e.g., Aug 2023 – Present) rather than year-only dates.")
        else:
            tips.append("Add start and end dates to every role, internship, and qualification.")
    else:
        date_score = 0.4
        tips.append("Add dates to your latest role and educational qualifications (e.g., Jun 2022 – Present).")

    total_score = round(min(10.0, comp_score + clarity_score + ach_score + date_score), 1)
    display_int = int(round(total_score))

    primary_tip = tips[0] if tips else "Great job! Your CV is well-structured, quantified, and ATS-ready."
    headline_feedback = f"{display_int}/10 · {primary_tip}"

    return {
        "total_score": total_score,
        "display_score": f"{display_int}/10",
        "max_score": 10.0,
        "is_readable": True,
        "headline_feedback": headline_feedback,
        "breakdown": {
            "completeness": {"score": comp_score, "max": 3.0},
            "clarity_and_structure": {"score": clarity_score, "max": 3.0},
            "examples_and_achievements": {"score": ach_score, "max": 2.0},
            "consistent_dates_and_details": {"score": date_score, "max": 2.0},
        },
        "improvement_tips": tips,
        "strengths": strengths,
    }