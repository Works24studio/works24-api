import re
from app.platform.modules.candidate.constants import normalize_skill_name

HONORIFICS_REGEX = re.compile(r"^(?:mr|mrs|ms|miss|dr|prof|shri|smt)\.?\s+", re.IGNORECASE)
CORP_SUFFIX_REGEX = re.compile(
    r"\b(?:private\s+limited|pvt\.?\s*ltd\.?|limited|ltd\.?|inc\.?|incorporated|llp|llc|corp\.?|corporation|co\.?)\b",
    re.IGNORECASE,
)

TITLE_ALIASES: dict[str, str] = {
    "hr exec": "Human Resources Executive",
    "hr executive": "Human Resources Executive",
    "human resources executive": "Human Resources Executive",
    "sr software engineer": "Senior Software Engineer",
    "senior software engineer": "Senior Software Engineer",
    "sde": "Software Development Engineer",
    "sde 1": "Software Development Engineer I",
    "sde 2": "Software Development Engineer II",
    "sde i": "Software Development Engineer I",
    "sde ii": "Software Development Engineer II",
    "swe": "Software Engineer",
    "frontend dev": "Frontend Developer",
    "backend dev": "Backend Developer",
    "full stack dev": "Full Stack Developer",
    "pm": "Product Manager",
    "ba": "Business Analyst",
    "qa": "Quality Assurance Engineer",
}

DEGREE_ALIASES: dict[str, str] = {
    "btech": "Bachelor of Technology",
    "b tech": "Bachelor of Technology",
    "bachelor of technology": "Bachelor of Technology",
    "be": "Bachelor of Engineering",
    "b e": "Bachelor of Engineering",
    "bachelor of engineering": "Bachelor of Engineering",
    "bcom": "Bachelor of Commerce",
    "b com": "Bachelor of Commerce",
    "bachelor of commerce": "Bachelor of Commerce",
    "bsc": "Bachelor of Science",
    "b sc": "Bachelor of Science",
    "bachelor of science": "Bachelor of Science",
    "bca": "Bachelor of Computer Applications",
    "b c a": "Bachelor of Computer Applications",
    "ba": "Bachelor of Arts",
    "b a": "Bachelor of Arts",
    "bba": "Bachelor of Business Administration",
    "mtech": "Master of Technology",
    "m tech": "Master of Technology",
    "mca": "Master of Computer Applications",
    "mba": "Master of Business Administration",
    "msc": "Master of Science",
    "mcom": "Master of Commerce",
    "12th": "Senior Secondary (12th)",
    "xii": "Senior Secondary (12th)",
    "higher secondary": "Senior Secondary (12th)",
    "senior secondary": "Senior Secondary (12th)",
    "10th": "Secondary (10th)",
    "x": "Secondary (10th)",
    "diploma": "Diploma",
}


def normalize_person_name(name: str | None) -> str:
    if not name:
        return ""
    cleaned = " ".join(name.strip().split())
    cleaned = HONORIFICS_REGEX.sub("", cleaned)
    return " ".join(cleaned.lower().split())


def is_initial_name_variant(name_a: str, name_b: str) -> bool:
    """Detects 'S. Sharma' vs 'Shivam Sharma' so it is flagged as NEEDS_REVIEW."""
    tokens_a = [t.strip(".") for t in normalize_person_name(name_a).split() if t.strip(".")]
    tokens_b = [t.strip(".") for t in normalize_person_name(name_b).split() if t.strip(".")]
    if len(tokens_a) >= 2 and len(tokens_b) >= 2 and tokens_a[-1] == tokens_b[-1]:
        first_a, first_b = tokens_a[0], tokens_b[0]
        if (len(first_a) == 1 and first_b.startswith(first_a)) or (
            len(first_b) == 1 and first_a.startswith(first_b)
        ):
            return True
    return False


def normalize_phone_e164(phone: str | None, default_country_code: str = "+91") -> str:
    if not phone:
        return ""
    raw = phone.strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if raw.startswith("+"):
        return f"+{digits}"
    if len(digits) == 10:
        return f"{default_country_code}{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"{default_country_code}{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    return f"+{digits}"


def mask_email_value(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}****@{domain}"


def mask_phone_value(phone: str | None) -> str | None:
    if not phone:
        return None
    normalized = normalize_phone_e164(phone)
    if len(normalized) <= 6:
        return "******"
    country = normalized[:3] if normalized.startswith("+91") else normalized[:2]
    last4 = normalized[-4:]
    return f"{country} ******{last4}"


def normalize_company_name(company: str | None) -> str:
    if not company:
        return ""
    cleaned = re.sub(r"[.,()]", " ", company.strip())
    cleaned = CORP_SUFFIX_REGEX.sub(" ", cleaned)
    return " ".join(cleaned.lower().split())


def normalize_title_name(title: str | None) -> str:
    if not title:
        return ""
    cleaned = re.sub(r"[.,()\-/]", " ", title.strip().lower())
    cleaned = " ".join(cleaned.split())
    canonical = TITLE_ALIASES.get(cleaned, title.strip())
    return " ".join(canonical.lower().split())


def normalize_degree_name(degree: str | None) -> str:
    if not degree:
        return ""
    cleaned = re.sub(r"[.,()\-/]", " ", degree.strip().lower())
    cleaned = " ".join(cleaned.split())
    canonical = DEGREE_ALIASES.get(cleaned, degree.strip())
    return " ".join(canonical.lower().split())


def normalize_skill_tag(skill: str) -> str:
    return normalize_skill_name(skill)