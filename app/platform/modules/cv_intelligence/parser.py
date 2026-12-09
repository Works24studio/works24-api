import hashlib
import io
import json
import re
from collections import Counter
from docx import Document
from pypdf import PdfReader
from app.core.config import settings

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_REGEX = re.compile(r"(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{3,5}\)?[\s-]?)?\d{3,5}[\s-]?\d{4,5}")
LINKEDIN_REGEX = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[a-zA-Z0-9_-]+", re.IGNORECASE)
PORTFOLIO_URL_REGEX = re.compile(
    r"(?:https?://)?(?:www\.)?(?:github\.com|gitlab\.com|behance\.net|dribbble\.com|medium\.com|kaggle\.com|orcid\.org|ssrn\.com|linktr\.ee)/[a-zA-Z0-9_.-]+",
    re.IGNORECASE,
)
RAW_URL_REGEX = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

METRIC_REGEX = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*%|\b(?:₹|\$|rs\.?|inr|usd|eur|gbp)\s*\d+(?:[.,]\d+)?\s*(?:lpa|cr|k|m|b|lakh|crore)?\b|"
    r"\b\d+(?:\.\d+)?\s*(?:lpa|cr|lakh|crore)\b|\b\d+(?:\.\d+)?x\b|"
    r"\b(?:increased|reduced|improved|grew|saved|managed|led|delivered|closed|hired|built|processed|scaled|boosted|cut|generated|achieved|audited|reconciled|served|trained|resolved|exceeded|retained)\b[^.\n]{0,55}\b\d+\b)",
    re.IGNORECASE,
)

# Universal action verbs across Healthcare, Finance, Sales, Operations, Legal, Education, Admin & Tech
ACTION_VERBS = {
    "accelerated", "accounted", "achieved", "acquired", "administered", "advised", "allocated",
    "analyzed", "architected", "assessed", "audited", "automated", "balanced", "boosted",
    "budgeted", "built", "championed", "closed", "coached", "collaborated", "compiled",
    "conducted", "consolidated", "consulted", "coordinated", "counseled", "created", "cultivated",
    "decreased", "delivered", "designed", "developed", "diagnosed", "directed", "dispatched",
    "drafted", "drove", "educated", "elevated", "engineered", "established", "evaluated",
    "exceeded", "executed", "expanded", "facilitated", "forecasted", "formulated", "founded",
    "generated", "governed", "grew", "guided", "headed", "implemented", "improved",
    "increased", "initiated", "innovated", "inspected", "instructed", "integrated", "investigated",
    "launched", "led", "liaised", "maintained", "managed", "mentored", "migrated",
    "mitigated", "modernized", "monitored", "negotiated", "onboarded", "operated", "optimized",
    "orchestrated", "organized", "overhauled", "oversaw", "owned", "partnered", "pioneered",
    "planned", "prepared", "presented", "processed", "procured", "produced", "published",
    "reconciled", "recruited", "redesigned", "reduced", "reengineered", "regulated", "remediated",
    "reported", "represented", "researched", "resolved", "restructured", "retained", "revamped",
    "reviewed", "scaled", "scheduled", "secured", "served", "shipped", "sourced",
    "spearheaded", "standardized", "streamlined", "structured", "supervised", "supported",
    "surveyed", "trained", "transformed", "treated", "upgraded", "validated", "verified",
}

WEAK_OPENERS = (
    "responsible for", "worked on", "helped with", "assisted with", "tasked with",
    "duties included", "involved in", "handled", "did ", "was part of", "participated in",
)

SOFT_SKILL_SIGNALS = {
    "stakeholder & client management": ("stakeholder", "client", "customer", "cross-functional", "vendor", "patient", "partner", "executive"),
    "leadership & mentoring": ("mentored", "coached", "supervised", "led a team", "team of", "hired", "onboarded", "trained"),
    "problem solving & compliance": ("resolved", "troubleshot", "root cause", "diagnosed", "bottleneck", "mitigated", "audit", "compliance"),
    "communication & negotiation": ("presented", "authored", "documented", "negotiated", "workshop", "briefed", "counseled", "reported"),
    "ownership & execution": ("end-to-end", "spearheaded", "owned", "deadline", "prioritized", "turnaround", "delivered"),
}

LEADERSHIP_SIGNALS_REGEX = re.compile(
    r"\b(?:led\s+(?:a\s+)?team|team\s+of\s+\d+|mentored|managed\s+\d+|supervised|p&l|budget|stakeholders|cross-functional|hired|direct\s+reports|team\s+lead|manager|supervisor|head\s+of|president|captain|coordinator|chairperson|committee)\b",
    re.IGNORECASE,
)

BIAS_PII_PATTERNS = {
    "Date of Birth / Age": re.compile(r"\b(?:date\s+of\s+birth|d\.?o\.?b\.?|age\s*:)\b", re.IGNORECASE),
    "Marital Status": re.compile(r"\b(?:marital\s+status|married|unmarried|single)\b", re.IGNORECASE),
    "Religion / Nationality / Caste": re.compile(r"\b(?:religion|caste|hindu|muslim|christian|sikh|nationality\s*:)\b", re.IGNORECASE),
    "Parent / Spouse Name": re.compile(r"\b(?:father'?s?\s+name|mother'?s?\s+name|husband'?s?\s+name)\b", re.IGNORECASE),
}

DATE_RANGE_REGEX = re.compile(
    r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s.,'-]*\d{2,4}|\b(?:0?[1-9]|1[0-2])/\d{4}|\b(?:19|20)\d{2}\b)"
    r"\s*(?:-|–|—|to)\s*"
    r"(?:present|current|till\s*date|now|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s.,'-]*\d{2,4}|\b(?:0?[1-9]|1[0-2])/\d{4}|\b(?:19|20)\d{2}\b)",
    re.IGNORECASE,
)

MONTH_YEAR_REGEX = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s.,'-]*(?:19|20)\d{2}\b",
    re.IGNORECASE,
)
NUMERIC_DATE_REGEX = re.compile(r"\b(?:0?[1-9]|1[0-2])/(?:19|20)\d{2}\b")
YEAR_ONLY_RANGE_REGEX = re.compile(r"\b(?:19|20)\d{2}\s*(?:-|–|—|to)\s*(?:(?:19|20)\d{2}|present|current)\b", re.IGNORECASE)

SINGLE_DATE_TOKEN_REGEX = re.compile(
    r"(?:(?P<month_name>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s.,'-]*(?P<year_m>(?:19|20)\d{2})|"
    r"(?P<month_num>0?[1-9]|1[0-2])/(?P<year_n>(?:19|20)\d{2})|(?P<year_only>(?:19|20)\d{2}))",
    re.IGNORECASE,
)

MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

SECTION_HEADERS = {
    "summary": ("summary", "objective", "about me", "profile", "professional summary", "career objective", "executive summary", "career summary"),
    "experience": ("experience", "work history", "employment", "work experience", "career history", "professional experience", "clinical experience", "teaching experience"),
    "internships_projects": ("internship", "internships", "projects", "academic projects", "personal projects", "key projects", "coursework", "research", "case studies"),
    "skills": ("skills", "technical skills", "core competencies", "key skills", "technologies", "tools", "areas of expertise", "domain expertise", "competencies"),
    "education": ("education", "academic", "qualification", "qualifications", "educational background", "academic background", "academics"),
    "certifications": ("certification", "certifications", "licenses", "licensure", "awards", "achievements", "honors", "publications", "training"),
}

GENERIC_DOC_HEADERS = {"resume", "curriculum vitae", "cv", "bio data", "biodata", "profile"}

COMMON_TYPOS = {
    "managment": "management",
    "experiance": "experience",
    "recieved": "received",
    "acheived": "achieved",
    "responsibilites": "responsibilities",
    "developement": "development",
    "occured": "occurred",
    "seperate": "separate",
    "definately": "definitely",
    "coordianted": "coordinated",
    "implimented": "implemented",
    "communicaiton": "communication",
    "analyis": "analysis",
    "custmer": "customer",
    "finanical": "financial",
    "opertions": "operations",
}


def compute_bytes_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _parse_single_date_token(token: str) -> tuple[int | None, int | None, bool]:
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
            company = header_text[split_idx + 4 :].strip()
        elif "|" in header_text:
            left, right = [p.strip() for p in header_text.split("|", 1)]
            title, company = left, right
        elif " - " in header_text:
            left, right = [p.strip() for p in header_text.split(" - ", 1)]
            title, company = left, right
        elif idx + 1 < len(exp_lines) and not DATE_RANGE_REGEX.search(exp_lines[idx + 1]):
            next_line = exp_lines[idx + 1].strip()
            if len(next_line.split()) <= 8 and not next_line.startswith(("•", "-", "*")):
                company = next_line

        if title or company:
            entries.append(
                {
                    "company_name": (company or title)[:200],
                    "job_title": (title or company)[:200],
                    "start_month": start_month,
                    "start_year": start_year,
                    "end_month": end_month,
                    "end_year": end_year,
                    "is_current": is_current,
                }
            )
    return entries[:12]


def _extract_structured_educations(edu_lines: list[str]) -> list[dict]:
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


async def _enrich_with_openai_if_available(raw_text: str, parsed: dict) -> dict:
    """Optional structured LLM pass when OPENAI_API_KEY is configured; deterministic fallback always works."""
    if not settings.OPENAI_API_KEY:
        return parsed
    try:
        import httpx

        weak_list = parsed.get("weak_bullets", [])[:5]
        prompt = (
            "You are a universal career & resume specialist across ALL industries (healthcare, finance, sales, operations, "
            "education, legal, hospitality, engineering, and fresh graduates). Extract structured resume fields into strict JSON:\n"
            "- detected_name (string|null)\n"
            "- headline (string|null)\n"
            "- city (string|null)\n"
            "- detected_industry (string, e.g., Healthcare, Finance, Sales, Operations, Education, Engineering, General)\n"
            "- experiences (list of {company_name, job_title, start_month, start_year, end_month, end_year, is_current})\n"
            "- educations (list of {qualification, institution, graduation_year})\n"
            "- skills (list of strings)\n"
            "- bullet_rewrites: For EACH bullet in WEAK_BULLETS below, return an object "
            "{original_bullet, mistake_identified, improved_bullet, reason} where:\n"
            "  * mistake_identified explains the SPECIFIC flaw in THAT exact line (e.g., passive phrasing, missing client/volume scale, no outcome metric, or vague scope),\n"
            "  * improved_bullet rewrites THAT specific line using the candidate's actual domain context and realistic placeholder metrics ([X%], [N clients/cases]) without inventing false facts,\n"
            "  * reason explains clearly how the rewrite closes the mistake.\n"
            "Never repeat the same generic sentence across bullets.\n\n"
            f"WEAK_BULLETS:\n{json.dumps(weak_list)}\n\nRESUME:\n{raw_text[:6000]}"
        )
        async with httpx.AsyncClient(timeout=14.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                json={
                    "model": "gpt-4o-mini",
                    "response_format": {"type": "json_object"},
                    "temperature": 0.25,
                    "messages": [
                        {"role": "system", "content": "You are an expert universal career coach and resume analyst."},
                        {"role": "user", "content": prompt},
                    ],
                },
            )
            if resp.status_code == 200:
                data = json.loads(resp.json()["choices"][0]["message"]["content"])
                if data.get("detected_name"):
                    parsed["detected_name"] = data["detected_name"]
                if data.get("headline"):
                    parsed["detected_headline"] = data["headline"]
                if data.get("city"):
                    parsed["detected_city"] = data["city"]
                if data.get("detected_industry"):
                    parsed["detected_industry"] = data["detected_industry"]
                if data.get("experiences"):
                    parsed["experiences"] = data["experiences"][:12]
                if data.get("educations"):
                    parsed["educations"] = data["educations"][:8]
                if data.get("skills"):
                    merged = list(dict.fromkeys([*parsed.get("extracted_skills", []), *data["skills"]]))
                    parsed["extracted_skills"] = merged[:45]
                if data.get("bullet_rewrites"):
                    parsed["llm_bullet_rewrites"] = data["bullet_rewrites"][:5]
    except Exception:
        pass
    return parsed


def extract_and_parse_cv(content: bytes, file_ext: str, filename: str | None = None) -> dict:
    """
    Universal Works24 Pulse Document Parser:
    Extracts text, DOCX headers/footers, section order, bullet length distribution,
    word repetition, typos, bias/PII signals, dates consistency, and leadership/soft-skill cues.
    """
    ext = file_ext.lower().lstrip(".")
    lines: list[str] = []
    header_footer_lines: list[str] = []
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
        for section in doc.sections:
            for p in section.header.paragraphs:
                if p.text and p.text.strip():
                    header_footer_lines.append(p.text.strip())
            for p in section.footer.paragraphs:
                if p.text and p.text.strip():
                    header_footer_lines.append(p.text.strip())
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

    combined_lines = [*header_footer_lines, *lines]
    full_text = "\n".join(combined_lines)
    body_text = "\n".join(lines)
    word_count = len(full_text.split())

    if word_count < 25:
        return {
            "is_readable": False,
            "byte_size": len(content),
            "file_ext": ext,
            "filename": filename,
            "word_count": word_count,
            "page_count": page_count,
            "raw_text_preview": full_text[:500],
        }

    emails = list(dict.fromkeys(EMAIL_REGEX.findall(full_text)))
    body_emails = EMAIL_REGEX.findall(body_text)
    phones = list(
        dict.fromkeys([p.strip() for p in PHONE_REGEX.findall(full_text) if len(re.sub(r"\D", "", p)) >= 10])
    )
    linkedin_urls = list(dict.fromkeys(LINKEDIN_REGEX.findall(full_text)))
    portfolio_urls = list(dict.fromkeys(PORTFOLIO_URL_REGEX.findall(full_text)))
    all_urls = list(dict.fromkeys(RAW_URL_REGEX.findall(full_text)))
    links_trapped_in_header = bool(header_footer_lines) and not body_emails and bool(emails)

    detected_name = None
    for ln in lines[:6]:
        clean_cand = re.sub(r"[^A-Za-z\s.]", "", ln).strip()
        if (
            clean_cand
            and clean_cand.lower() not in GENERIC_DOC_HEADERS
            and "@" not in ln
            and not any(ch.isdigit() for ch in ln)
            and 2 <= len(clean_cand.split()) <= 5
        ):
            detected_name = clean_cand
            break

    detected_sections: dict[str, list[str]] = {k: [] for k in SECTION_HEADERS}
    section_order: list[str] = []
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
            if matched_header not in section_order:
                section_order.append(matched_header)
            continue
        if active_section:
            detected_sections[active_section].append(line)

    bullet_lines: list[str] = []
    for sec in ("experience", "internships_projects", "certifications"):
        for ln in detected_sections[sec]:
            if DATE_RANGE_REGEX.search(ln) and len(ln.split()) <= 10:
                continue
            if ln.startswith(("•", "-", "*", "▪", "►", "–")) or len(ln.split()) >= 7:
                bullet_lines.append(ln.lstrip("•-*▪►– ").strip())

    action_verb_hits = [
        b for b in bullet_lines if b and b.split()[0].strip(".,;:()").lower() in ACTION_VERBS
    ]
    weak_bullets = [
        b for b in bullet_lines
        if any(b.lower().startswith(w) for w in WEAK_OPENERS)
        or not METRIC_REGEX.search(b)
        or len(b.split()) < 7
        or len(b.split()) > 34
    ]
    bullet_word_lengths = [len(b.split()) for b in bullet_lines]
    ideal_length_bullets = [w for w in bullet_word_lengths if 10 <= w <= 28]

    starter_verbs = [b.split()[0].lower().strip(".,;:") for b in bullet_lines if b.split()]
    repeated_starters = {k: v for k, v in Counter(starter_verbs).items() if v >= 3}

    words_alpha = re.findall(r"\b[a-z]{4,}\b", full_text.lower())
    typos_found = sorted({f"{w} -> {COMMON_TYPOS[w]}" for w in words_alpha if w in COMMON_TYPOS})

    quantified_metrics = list(dict.fromkeys(m.strip() for m in METRIC_REGEX.findall(full_text)))
    date_ranges = DATE_RANGE_REGEX.findall(full_text)
    month_year_dates = MONTH_YEAR_REGEX.findall(full_text)
    numeric_dates = NUMERIC_DATE_REGEX.findall(full_text)
    year_only_ranges = YEAR_ONLY_RANGE_REGEX.findall(full_text)

    detected_soft_skills = [
        label for label, keywords in SOFT_SKILL_SIGNALS.items()
        if any(kw in full_text.lower() for kw in keywords)
    ]
    leadership_hits = list(dict.fromkeys(m.strip() for m in LEADERSHIP_SIGNALS_REGEX.findall(full_text)))
    bias_triggers = [label for label, pat in BIAS_PII_PATTERNS.items() if pat.search(full_text)]

    raw_skill_tokens: list[str] = []
    for sk_line in detected_sections["skills"]:
        parts = re.split(r"[,|•;/·:]", sk_line)
        for p in parts:
            cleaned = p.strip(" -•*:")
            if 1 <= len(cleaned) <= 45 and not cleaned.lower().startswith(("skills", "technical", "tools", "core")):
                raw_skill_tokens.append(cleaned)

    combined_exp_lines = detected_sections["experience"] + detected_sections["internships_projects"]
    parsed_experiences = _extract_structured_experiences(combined_exp_lines)
    parsed_educations = _extract_structured_educations(detected_sections["education"])

    parse_signals = [
        bool(detected_name),
        bool(emails),
        bool(phones),
        len(section_order) >= 3,
        bool(parsed_experiences or detected_sections["internships_projects"]),
        bool(parsed_educations),
        len(raw_skill_tokens) >= 3,
        table_count <= 2,
    ]
    ats_parse_rate = int(round((sum(1 for s in parse_signals if s) / len(parse_signals)) * 100))

    return {
        "is_readable": True,
        "byte_size": len(content),
        "file_ext": ext,
        "filename": filename,
        "word_count": word_count,
        "page_count": page_count,
        "table_count": table_count,
        "ats_parse_rate": ats_parse_rate,
        "detected_name": detected_name,
        "emails": emails,
        "phones": phones,
        "linkedin_urls": linkedin_urls,
        "portfolio_urls": portfolio_urls,
        "all_urls": all_urls,
        "links_trapped_in_header": links_trapped_in_header,
        "sections_present": {k: len(v) > 0 for k, v in detected_sections.items()},
        "section_order": section_order,
        "sections": detected_sections,
        "experiences": parsed_experiences,
        "educations": parsed_educations,
        "bullet_lines": bullet_lines[:30],
        "bullet_count": len(bullet_lines),
        "ideal_length_bullet_count": len(ideal_length_bullets),
        "action_verb_bullet_count": len(action_verb_hits),
        "weak_bullets": weak_bullets[:6],
        "repeated_starters": repeated_starters,
        "typos_found": typos_found,
        "quantified_metrics": quantified_metrics[:15],
        "quantified_metric_count": len(quantified_metrics),
        "date_ranges": date_ranges,
        "month_year_date_count": len(month_year_dates),
        "numeric_date_count": len(numeric_dates),
        "year_only_range_count": len(year_only_ranges),
        "detected_soft_skills": detected_soft_skills,
        "leadership_hits": leadership_hits[:10],
        "bias_triggers": bias_triggers,
        "extracted_skills": list(dict.fromkeys(raw_skill_tokens))[:45],
        "raw_text_preview": full_text[:1800],
    }