EMPLOYMENT_TYPES = [
    "FULL_TIME",
    "PART_TIME",
    "CONTRACT",
    "TEMPORARY",
    "FREELANCE",
    "INTERNSHIP",
    "APPRENTICESHIP",
]

CURRENT_EMPLOYMENT_STATUSES = [
    "WORKING",
    "NOT_CURRENTLY_WORKING",
    "STUDYING",
    "SELF_EMPLOYED",
]

WORK_MODES = ["ON_SITE", "HYBRID", "REMOTE"]

AVAILABILITY_TYPES = ["IMMEDIATE", "NOTICE_PERIOD", "SPECIFIC_DATE"]

PREFERRED_INDUSTRY_OPTIONS = [
    "IT & Software",
    "Banking & Financial Services",
    "Manufacturing",
    "Retail & E-commerce",
    "Healthcare",
    "Education",
    "Logistics & Supply Chain",
    "Real Estate & Construction",
    "Hospitality",
    "Other",
    "Open to Any Industry",
]

SKILL_ALIAS_MAP: dict[str, str] = {
    "ms excel": "Microsoft Excel",
    "excel": "Microsoft Excel",
    "reactjs": "React",
    "react.js": "React",
    "nodejs": "Node.js",
    "node": "Node.js",
    "postgres": "PostgreSQL",
    "python3": "Python",
    "hr ops": "HR Operations",
    "talent acquisition": "Talent Acquisition",
    "powerbi": "Power BI",
}


def normalize_skill_name(raw: str) -> str:
    cleaned = " ".join(raw.strip().split())
    lower_key = cleaned.lower()
    if lower_key in SKILL_ALIAS_MAP:
        return SKILL_ALIAS_MAP[lower_key]
    return cleaned