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
                "label": "Complete your full name, verified contact, and current city",
                "points": 10,
            }
        )

    if profile.headline and profile.headline.strip():
        score += 5
    else:
        checklist.append(
            {
                "section_key": "basic_details",
                "label": "Add a clear profile headline (e.g., HR Executive with 3 years of experience)",
                "points": 5,
            }
        )

    if profile.about_me and profile.about_me.strip():
        score += 5
    else:
        checklist.append(
            {
                "section_key": "basic_details",
                "label": "Write a short About Me summary",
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
                        "label": "Describe your responsibilities and achievements in your latest role",
                        "points": 5,
                    }
                )
        else:
            checklist.append(
                {
                    "section_key": "work_experience",
                    "label": "Add at least one work experience entry",
                    "points": 25,
                }
            )
    else:  # FRESHER
        has_fresher_proof = bool(profile.experiences) or bool(profile.projects)
        if has_fresher_proof:
            score += 25
        else:
            checklist.append(
                {
                    "section_key": "projects_internships",
                    "label": "Add an internship or academic/personal project to showcase your hands-on skills",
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
                "label": "Add your highest educational qualification",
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
                "label": "Add at least 3 key skills to boost AI job matching",
                "points": 7,
            }
        )
    else:
        checklist.append(
            {
                "section_key": "skills",
                "label": "Add key skills relevant to your target roles",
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
                "label": "Complete your preferred roles, work mode, locations, and availability",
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
                "label": "Upload your latest CV (PDF or DOCX) for instant CV quality & match review",
                "points": 7,
            }
        )

    if profile.linkedin_url or profile.portfolio_github_url or profile.certifications:
        score += 3
    else:
        checklist.append(
            {
                "section_key": "links_certifications",
                "label": "Add a LinkedIn URL, GitHub/Portfolio link, or certification",
                "points": 3,
            }
        )

    return {
        "completeness_score": min(100, score),
        "missing_items": checklist,
    }