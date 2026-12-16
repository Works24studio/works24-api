from io import BytesIO
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from app.platform.modules.cv_builder.schemas import CvBuilderDocumentSchema

INK_DARK = colors.HexColor("#111827")
INK_MUTED = colors.HexColor("#374151")
RULE_COLOR = colors.HexColor("#9CA3AF")


def _esc(text: str | None) -> str:
    if not text:
        return ""
    return escape(text.strip())


def _build_filename(full_name: str | None) -> str:
    if not full_name:
        return "Works24_ATS_CV.pdf"
    slug = re.sub(r"[^A-Za-z0-9]+", "_", full_name.strip()).strip("_")
    return f"{slug[:50]}_ATS_CV.pdf" if slug else "Works24_ATS_CV.pdf"


def render_ats_cv_pdf(doc: CvBuilderDocumentSchema) -> tuple[bytes, str]:
    buffer = BytesIO()
    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title=f"{doc.header.full_name or 'Candidate'} - ATS CV",
        author=doc.header.full_name or "Works24 Candidate",
    )

    base = getSampleStyleSheet()

    name_style = ParagraphStyle(
        "CvName",
        parent=base["Normal"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=22,
        textColor=INK_DARK,
        spaceAfter=2,
    )
    headline_style = ParagraphStyle(
        "CvHeadline",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=10.5,
        leading=14,
        textColor=INK_MUTED,
        spaceAfter=4,
    )
    contact_style = ParagraphStyle(
        "CvContact",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12.5,
        textColor=INK_MUTED,
        spaceAfter=8,
    )
    section_heading_style = ParagraphStyle(
        "CvSectionHeading",
        parent=base["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=14,
        textColor=INK_DARK,
        spaceBefore=10,
        spaceAfter=2,
    )
    item_title_style = ParagraphStyle(
        "CvItemTitle",
        parent=base["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13.5,
        textColor=INK_DARK,
        spaceBefore=4,
        spaceAfter=1,
    )
    item_meta_style = ParagraphStyle(
        "CvItemMeta",
        parent=base["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=9,
        leading=12.5,
        textColor=INK_MUTED,
        spaceAfter=2,
    )
    body_style = ParagraphStyle(
        "CvBody",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13.5,
        textColor=INK_DARK,
        spaceAfter=3,
    )
    bullet_style = ParagraphStyle(
        "CvBullet",
        parent=body_style,
        leftIndent=12,
        firstLineIndent=-8,
        spaceAfter=2,
    )

    story: list = []

    def add_section_header(title: str) -> None:
        story.append(Paragraph(_esc(title.upper()), section_heading_style))
        story.append(
            HRFlowable(
                width="100%",
                thickness=0.7,
                color=RULE_COLOR,
                spaceBefore=0,
                spaceAfter=5,
            )
        )

    # 1. Header
    if doc.header.full_name:
        story.append(Paragraph(_esc(doc.header.full_name), name_style))
    if doc.header.headline:
        story.append(Paragraph(_esc(doc.header.headline), headline_style))

    contact_parts = [
        p
        for p in [
            doc.header.location,
            doc.header.phone,
            doc.header.email,
            doc.header.linkedin_url,
            doc.header.portfolio_url,
        ]
        if p
    ]
    if contact_parts:
        story.append(
            Paragraph("  |  ".join(_esc(p) for p in contact_parts), contact_style)
        )

    # 2. Professional Summary
    if doc.summary:
        add_section_header("Professional Summary")
        story.append(Paragraph(_esc(doc.summary).replace("\n", "<br/>"), body_style))

    # 3. Work Experience
    valid_exps = [
        e
        for e in doc.experiences
        if any([e.job_title, e.company, e.start_date, e.end_date, e.bullets])
    ]
    if valid_exps:
        add_section_header("Work Experience")
        for exp in valid_exps:
            block = []
            title_parts = [p for p in [exp.job_title, exp.company] if p]
            if title_parts:
                block.append(
                    Paragraph(" — ".join(_esc(p) for p in title_parts), item_title_style)
                )

            end_label = "Present" if exp.is_current else exp.end_date
            date_range = " - ".join([d for d in [exp.start_date, end_label] if d])
            meta_parts = [p for p in [date_range, exp.location] if p]
            if meta_parts:
                block.append(
                    Paragraph("  |  ".join(_esc(p) for p in meta_parts), item_meta_style)
                )

            for bullet in exp.bullets:
                block.append(Paragraph(f"• {_esc(bullet)}", bullet_style))

            block.append(Spacer(1, 3))
            story.append(KeepTogether(block))

    # 4. Education
    valid_edus = [
        e
        for e in doc.educations
        if any([e.degree, e.institution, e.field_of_study, e.graduation_year, e.grade])
    ]
    if valid_edus:
        add_section_header("Education")
        for edu in valid_edus:
            block = []
            degree_line = " in ".join([p for p in [edu.degree, edu.field_of_study] if p])
            if degree_line:
                block.append(Paragraph(_esc(degree_line), item_title_style))

            meta_parts = [
                p
                for p in [
                    edu.institution,
                    edu.location,
                    edu.graduation_year,
                    f"Grade: {edu.grade}" if edu.grade else None,
                ]
                if p
            ]
            if meta_parts:
                block.append(
                    Paragraph("  |  ".join(_esc(p) for p in meta_parts), item_meta_style)
                )

            block.append(Spacer(1, 2))
            story.append(KeepTogether(block))

    # 5. Skills
    if doc.skills:
        add_section_header("Skills")
        story.append(Paragraph(", ".join(_esc(s) for s in doc.skills), body_style))

    # 6. Projects
    valid_projects = [
        p
        for p in doc.projects
        if any([p.name, p.role_or_tech, p.date_range, p.url, p.bullets])
    ]
    if valid_projects:
        add_section_header("Projects")
        for proj in valid_projects:
            block = []
            title_parts = [p for p in [proj.name, proj.role_or_tech] if p]
            if title_parts:
                block.append(
                    Paragraph(" — ".join(_esc(p) for p in title_parts), item_title_style)
                )

            meta_parts = [p for p in [proj.date_range, proj.url] if p]
            if meta_parts:
                block.append(
                    Paragraph("  |  ".join(_esc(p) for p in meta_parts), item_meta_style)
                )

            for bullet in proj.bullets:
                block.append(Paragraph(f"• {_esc(bullet)}", bullet_style))

            block.append(Spacer(1, 3))
            story.append(KeepTogether(block))

    # 7. Certifications
    valid_certs = [
        c for c in doc.certifications if any([c.name, c.issuer, c.year, c.credential_url])
    ]
    if valid_certs:
        add_section_header("Certifications")
        for cert in valid_certs:
            parts = [p for p in [cert.name, cert.issuer, cert.year, cert.credential_url] if p]
            story.append(
                Paragraph(f"• {'  |  '.join(_esc(p) for p in parts)}", bullet_style)
            )

    # 8. Custom Sections
    for section in doc.custom_sections:
        if section.title and section.items:
            add_section_header(section.title)
            for item in section.items:
                story.append(Paragraph(f"• {_esc(item)}", bullet_style))

    # Fallback if user downloads a completely blank CV
    if not story:
        story.append(
            Paragraph(
                "Add your details in the Works24 CV Builder to generate your ATS-friendly resume.",
                body_style,
            )
        )

    pdf.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes, _build_filename(doc.header.full_name)