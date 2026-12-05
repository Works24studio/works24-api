from app.shared.models.candidate import CandidateProfile


def calculate_profile_completeness(profile: CandidateProfile, user_is_verified: bool) -> dict:
    score = 0
    checklist: list[dict] = []

    # 1. Basic Details (20 pts)
    if profile.full_name and profile.current_city and user_is_verified:
        score += 10
    else:
        checklist.append(
            {
                "section_key": "basic_details",
                "label": "Confirm your full name, verified contact details, and current city so recruiters can reach you",
                "points": 10,
            }
        )

    if profile.headline and profile.headline.strip():
        score += 5
    else:
        checklist.append(
            {
                "section_key": "basic_details",
                "label": "Add a clear role headline (e.g., Product Analyst with 3 years of experience)",
                "points": 5,
            }
        )

    if profile.about_me and profile.about_me.strip():
        score += 5
    else:
        checklist.append(
            {
                "section_key": "basic_details",
                "label": "Write a brief summary highlighting your strengths and career goals",
                "points": 5,
            }
        )

    # 2. Experience or Fresher Internships/Projects (25 pts)
    if profile.experience_mode == "EXPERIENCED":
        if profile.experiences:
            score += 20
            if any((e.description or "").strip() for e in profile.experiences):
                score += 5
            else:
                checklist.append(
                    {
                        "section_key": "work_experience",
                        "label": "Add key responsibilities and measurable wins to your latest role",
                        "points": 5,
                    }
                )
        else:
            checklist.append(
                {
                    "section_key": "work_experience",
                    "label": "Add your work experience so recruiters can evaluate your track record",
                    "points": 25,
                }
            )
    else:
        has_fresher_proof = bool(profile.experiences) or bool(profile.projects)
        if has_fresher_proof:
            score += 25
        else:
            checklist.append(
                {
                    "section_key": "projects_internships",
                    "label": "Add an internship, capstone, or personal project to demonstrate practical skills",
                    "points": 25,
                }
            )

    # 3. Education (15 pts)
    if profile.educations:
        score += 15
    else:
        checklist.append(
            {
                "section_key": "education",
                "label": "Add your degree or highest qualification to complete your academic background",
                "points": 15,
            }
        )

    # 4. Key Skills (15 pts)
    skill_count = len(profile.skills)
    if skill_count >= 3:
        score += 15
    elif skill_count >= 1:
        score += 8
        checklist.append(
            {
                "section_key": "skills",
                "label": "Add at least 3 core skills so AI job matching can pair you with relevant roles",
                "points": 7,
            }
        )
    else:
        checklist.append(
            {
                "section_key": "skills",
                "label": "Add key skills aligned with the roles you want next",
                "points": 15,
            }
        )

    # 5. Job Preferences (15 pts)
    has_locations = bool(profile.preferred_work_locations) or profile.work_mode == "REMOTE"
    if profile.preferred_job_roles and profile.work_mode and has_locations and profile.availability_type:
        score += 15
    else:
        checklist.append(
            {
                "section_key": "job_preferences",
                "label": "Set your target roles, work mode, preferred cities, and notice period/availability",
                "points": 15,
            }
        )

    # 6. CV & Optional Links / Certifications (10 pts)
    if profile.cv_public_id:
        score += 7
    else:
        checklist.append(
            {
                "section_key": "cv_upload",
                "label": "Upload your resume (PDF or DOCX) to run Works24 Pulse and 100-point profile sync",
                "points": 7,
            }
        )

    if profile.linkedin_url or profile.portfolio_github_url or profile.certifications:
        score += 3
    else:
        checklist.append(
            {
                "section_key": "links_certifications",
                "label": "Link your LinkedIn, portfolio/GitHub, or a relevant certification for extra credibility",
                "points": 3,
            }
        )

    return {
        "completeness_score": min(100, score),
        "missing_items": checklist,
    }