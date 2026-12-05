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
    "Media & Marketing",
    "Consulting & Advisory",
    "Other",
    "Open to Any Industry",
]

SKILL_ALIAS_MAP: dict[str, str] = {
    "ms excel": "Microsoft Excel",
    "excel": "Microsoft Excel",
    "advanced excel": "Microsoft Excel",
    "ms word": "Microsoft Word",
    "ms office": "Microsoft Office",
    "powerpoint": "Microsoft PowerPoint",
    "ms powerpoint": "Microsoft PowerPoint",
    "reactjs": "React",
    "react.js": "React",
    "react js": "React",
    "nextjs": "Next.js",
    "next.js": "Next.js",
    "next js": "Next.js",
    "nodejs": "Node.js",
    "node": "Node.js",
    "node.js": "Node.js",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "python3": "Python",
    "py": "Python",
    "js": "JavaScript",
    "ts": "TypeScript",
    "aws": "Amazon Web Services",
    "gcp": "Google Cloud Platform",
    "k8s": "Kubernetes",
    "hr ops": "HR Operations",
    "human resources": "HR Operations",
    "talent acquisition": "Talent Acquisition",
    "recruitment": "Talent Acquisition",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "sql server": "Microsoft SQL Server",
    "mssql": "Microsoft SQL Server",
}


def normalize_skill_name(raw: str) -> str:
    cleaned = " ".join((raw or "").strip().split())
    if not cleaned:
        return ""
    lower_key = cleaned.lower()
    if lower_key in SKILL_ALIAS_MAP:
        return SKILL_ALIAS_MAP[lower_key]
    return cleaned