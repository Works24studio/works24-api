import hashlib
import io
import re
from docx import Document
from pypdf import PdfReader

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_REGEX = re.compile(r"(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{3,5}\)?[\s-]?)?\d{3,5}[\s-]?\d{4,5}")
LINKEDIN_REGEX = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[a-zA-Z0-9_-]+", re.IGNORECASE)
GITHUB_PORTFOLIO_REGEX = re.compile(
    r"(?:https?://)?(?:www\.)?(?:github\.com|gitlab\.com|behance\.net|dribbble\.com)/[a-zA-Z0-9_-]+",
    re.IGNORECASE,
)

# Quantified metrics: %, currency (₹, $, LPA, Cr, K), multipliers (2x, 10x), numeric team/KPI wins
METRIC_REGEX = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*%|\b(?:₹|\$|rs\.?|inr|usd)\s*\d+(?:[.,]\d+)?\s*(?:lpa|cr|k|m|b|lakh|crore)?\b|\b\d+(?:\.\d+)?\s*(?:lpa|cr|lakh|crore)\b|\b\d+x\b|\b(?:increased|reduced|improved|grew|saved|managed|led|delivered|closed|hired|built|processed)\b[^.\n]{0,45}\b\d+\b)",
    re.IGNORECASE,
)

ACTION_VERBS = {
    "achieved", "architected", "automated", "built", "closed", "coordinated", "created",
    "decreased", "delivered", "designed", "developed", "drove", "engineered", "established",
    "executed", "expanded", "generated", "grew", "implemented", "improved", "increased",
    "initiated", "launched", "led", "managed", "mentored", "migrated", "negotiated",
    "optimized", "orchestrated", "organized", "owned", "reduced", "redesigned", "resolved",
    "scaled", "spearheaded", "streamlined", "supervised", "trained", "transformed",
}

DATE_RANGE_REGEX = re.compile(
    r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s.,'-]*\d{2,4}|\b(?:0?[1-9]|1[0-2])/\d{4}|\b(?:19|20)\d{2}\b)"
    r"\s*(?:-|–|—|to)\s*"
    r"(?:present|current|till\s*date|now|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s.,'-]*\d{2,4}|\b(?:0?[1-9]|1[0-2])/\d{4}|\b(?:19|20)\d{2}\b)",
    re.IGNORECASE,
)

MONTH_YEAR_REGEX = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s.,'-]*(?:19|20)\d{2}\b|\b(?:0?[1-9]|1[0-2])/(?:19|20)\d{2}\b",
    re.IGNORECASE,
)

SINGLE_DATE_TOKEN_REGEX = re.compile(
    r"(?:(?P<month_name>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s.,'-]*(?P<year_m>(?:19|20)\d{2})|(?P<month_num>0?[1-9]|1[0-2])/(?P<year_n>(?:19|20)\d{2})|(?P<year_only>(?:19|20)\d{2}))",
    re.IGNORECASE,
)

MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

SECTION_HEADERS = {
    "experience": ("experience", "work history", "employment", "work experience", "career history"),
    "internships_projects": ("internship", "internships", "projects", "academic projects", "personal projects", "coursework"),
    "education": ("education", "academic", "qualification", "qualifications", "educational background"),
    "skills": ("skills", "technical skills", "core competencies", "key skills", "technologies", "tools"),
    "summary": ("summary", "objective", "about me", "profile", "professional summary"),
    "certifications": ("certification", "certifications", "licenses", "awards", "achievements"),
}


def compute_bytes_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _parse_single_date_token(token: str) -> tuple[int | None, int | None, bool]:
    """Returns (month, year, is_current)."""
    low = token.strip().lower()
    if any(k in low for k in ("present", "current", "till date", "now")):
        return None, None, True
    m = SINGLE_DATE_TOKEN_REGEX.search(low)
    if not m:
        return None, None, False
    if m.group("month_name") and m.group("year_m"):
        return MONTH_MAP.get(m.group("month_name").lower()), int(m.group("year_m")), False
    if m.group("month_num") and m.group("year_n"):
        return int(m.group("month_num")), int(m.group("year_n")), False
    if m.group("year_only"):
        return None, int(m.group("year_only")), False
    return None, None, False


def _extract_structured_experiences(exp_lines: list[str]) -> list[dict]:
    """Parses role, company, and start/end dates from CV Experience / Internship lines."""
    entries: list[dict] = []
    for idx, line in enumerate(exp_lines):
        rng_match = DATE_RANGE_REGEX.search(line)
        if not rng_match:
            continue
        raw_range = rng_match.group(0)
        parts = re.split(r"\s*(?:-|–|—|to)\s*", raw_range, maxsplit=1, flags=re.IGNORECASE)
        start_month, start_year, _ = _parse_single_date_token(parts[0])
        end_month, end_year, is_current = (
            _parse_single_date_token(parts[1]) if len(parts) > 1 else (None, None, False)
        )
        if not start_year:
            continue

        header_text = DATE_RANGE_REGEX.sub("", line).strip(" |-–—•,")
        if not header_text and idx > 0:
            header_text = exp_lines[idx - 1].strip(" |-–—•,")

        title = header_text
        company = ""
        if " at " in header_text.lower():
            split_idx = header_text.lower().index(" at ")
            title = header_text[:split_idx].strip()
            company = header_text[split_idx + 4:].strip()
        elif "|" in header_text:
            left, right = [p.strip() for p in header_text.split("|", 1)]
            title, company = left, right
        elif " - " in header_text:
            left, right = [p.strip() for p in header_text.split(" - ", 1)]
            title, company = left, right
        elif idx + 1 < len(exp_lines) and not DATE_RANGE_REGEX.search(exp_lines[idx + 1]):
            next_line = exp_lines[idx + 1].strip()
            if len(next_line.split()) <= 7 and not next_line.startswith(("•", "-", "*")):
                company = next_line

        if title or company:
            entries.append(
                {
                    "company_name": company or title,
                    "job_title": title or company,
                    "start_month": start_month,
                    "start_year": start_year,
                    "end_month": end_month,
                    "end_year": end_year,
                    "is_current": is_current,
                }
            )
    return entries[:12]


def _extract_structured_educations(edu_lines: list[str]) -> list[dict]:
    """Parses qualification, institution, and graduation year from CV Education lines."""
    entries: list[dict] = []
    year_regex = re.compile(r"\b((?:19|20)\d{2})\b")
    for idx, line in enumerate(edu_lines):
        years = year_regex.findall(line)
        if not years:
            continue
        grad_year = int(years[-1])
        clean_line = year_regex.sub("", line).strip(" |-–—•,()")
        qualification = clean_line
        institution = ""
        if "|" in clean_line:
            qualification, institution = [p.strip() for p in clean_line.split("|", 1)]
        elif " - " in clean_line:
            qualification, institution = [p.strip() for p in clean_line.split(" - ", 1)]
        elif "," in clean_line:
            qualification, institution = [p.strip() for p in clean_line.split(",", 1)]
        elif idx + 1 < len(edu_lines) and not year_regex.search(edu_lines[idx + 1]):
            institution = edu_lines[idx + 1].strip(" |-–—•,")

        if qualification:
            entries.append(
                {
                    "qualification": qualification[:150],
                    "institution": institution[:255],
                    "graduation_year": grad_year,
                }
            )
    return entries[:8]


def extract_and_parse_cv(content: bytes, file_ext: str) -> dict:
    """
    Extracts structured signals from PDF or DOCX bytes for CV Quality Scoring & Sync.
    Handles scanned/image-only PDFs gracefully with is_readable=False.
    """
    ext = file_ext.lower().lstrip(".")
    lines: list[str] = []
    page_count = 1
    table_count = 0

    if ext == "pdf":
        reader = PdfReader(io.BytesIO(content))
        page_count = len(reader.pages)
        for page in reader.pages:
            page_text = page.extract_text() or ""
            lines.extend([ln.strip() for ln in page_text.splitlines() if ln.strip()])
    elif ext == "docx":
        doc = Document(io.BytesIO(content))
        table_count = len(doc.tables)
        for para in doc.paragraphs:
            if para.text and para.text.strip():
                lines.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                row_vals = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
                if row_vals:
                    lines.append(" | ".join(dict.fromkeys(row_vals)))
    else:
        return {"is_readable": False, "error": "Unsupported file format"}

    full_text = "\n".join(lines)
    word_count = len(full_text.split())

    # Scanned / image-only PDF check (< 25 words extracted)
    if word_count < 25:
        return {
            "is_readable": False,
            "word_count": word_count,
            "page_count": page_count,
            "raw_text_preview": full_text[:500],
        }

    # Contact & Link Detection
    emails = list(dict.fromkeys(EMAIL_REGEX.findall(full_text)))
    phones = list(dict.fromkeys([p.strip() for p in PHONE_REGEX.findall(full_text) if len(re.sub(r"\D", "", p)) >= 10]))
    linkedin_urls = LINKEDIN_REGEX.findall(full_text)
    portfolio_urls = GITHUB_PORTFOLIO_REGEX.findall(full_text)

    # Top line candidate name heuristic
    top_lines = [ln for ln in lines[:5] if "@" not in ln and not any(ch.isdigit() for ch in ln)]
    detected_name = top_lines[0] if top_lines else None

    # Section segmentation
    detected_sections: dict[str, list[str]] = {k: [] for k in SECTION_HEADERS}
    active_section: str | None = None

    for line in lines:
        normalized_line = re.sub(r"[:\-_|#•*]", "", line).strip().lower()
        matched_header = None
        if len(normalized_line.split()) <= 4:
            for sec_key, aliases in SECTION_HEADERS.items():
                if normalized_line in aliases:
                    matched_header = sec_key
                    break
        if matched_header:
            active_section = matched_header
            continue
        if active_section:
            detected_sections[active_section].append(line)

    # Bullet, Action Verb, Metric, and Date Extraction
    bullet_lines = [
        ln for ln in lines
        if ln.startswith(("•", "-", "*", "▪", "►")) or (len(ln.split()) >= 6 and any(w in ACTION_VERBS for w in ln.lower().split()[:3]))
    ]
    action_verb_hits = [
        ln for ln in bullet_lines
        if any(word.strip(".,;:()•-*").lower() in ACTION_VERBS for word in ln.split()[:4])
    ]
    quantified_metrics = list(dict.fromkeys(m.strip() for m in METRIC_REGEX.findall(full_text)))
    date_ranges = DATE_RANGE_REGEX.findall(full_text)
    month_year_dates = MONTH_YEAR_REGEX.findall(full_text)

    # Extract skills list from skills section
    raw_skill_tokens: list[str] = []
    for sk_line in detected_sections["skills"]:
        parts = re.split(r"[,|•;/·]", sk_line)
        for p in parts:
            cleaned = p.strip(" -•*:")
            if 1 <= len(cleaned) <= 45 and not cleaned.lower().startswith("skills"):
                raw_skill_tokens.append(cleaned)

    # Structured experiences & educations for 100-Point CV-Profile Sync Engine
    combined_exp_lines = detected_sections["experience"] + detected_sections["internships_projects"]
    parsed_experiences = _extract_structured_experiences(combined_exp_lines)
    parsed_educations = _extract_structured_educations(detected_sections["education"])

    return {
        "is_readable": True,
        "word_count": word_count,
        "page_count": page_count,
        "table_count": table_count,
        "detected_name": detected_name,
        "emails": emails,
        "phones": phones,
        "linkedin_urls": linkedin_urls,
        "portfolio_urls": portfolio_urls,
        "sections_present": {k: len(v) > 0 for k, v in detected_sections.items()},
        "sections": detected_sections,
        "experiences": parsed_experiences,
        "educations": parsed_educations,
        "bullet_count": len(bullet_lines),
        "action_verb_bullet_count": len(action_verb_hits),
        "quantified_metrics": quantified_metrics[:15],
        "quantified_metric_count": len(quantified_metrics),
        "date_ranges": date_ranges,
        "month_year_date_count": len(month_year_dates),
        "extracted_skills": list(dict.fromkeys(raw_skill_tokens))[:40],
        "raw_text_preview": full_text[:1500],
    }