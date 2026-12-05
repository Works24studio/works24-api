import textwrap
from datetime import datetime, timezone


def _pdf_escape(text: str) -> str:
    ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pulse_audit_pdf(
    candidate_name: str,
    cv_filename: str,
    quality_report: dict,
    sync_report: dict | None = None,
) -> bytes:
    """
    Builds a crisp, multi-page Works24 Pulse Resume Audit Report PDF natively
    with 7-Pillar scorecard, priority fixes, and side-by-side AI bullet rewrites.
    """
    generated_at = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    score_100 = quality_report.get("overall_score_100", 0)
    score_10 = quality_report.get("total_score", 0.0)
    parse_rate = quality_report.get("ats_parse_rate", 0)
    persona = quality_report.get("detected_persona", "CANDIDATE").replace("_", " ").title()
    peer_bench = quality_report.get("peer_benchmark", "")

    lines: list[tuple[str, int, str]] = [
        ("WORKS24 PULSE - EXECUTIVE RESUME & ATS AUDIT REPORT", 15, "BOLD"),
        (f"Candidate: {candidate_name}  |  File: {cv_filename}", 10, "REG"),
        (f"Generated: {generated_at}  |  Track: {persona}", 9, "REG"),
        ("-" * 92, 9, "REG"),
        (f"OVERALL PULSE SCORE: {score_100}/100 ({score_10}/10)   |   ATS PARSE RATE: {parse_rate}%", 12, "BOLD"),
        (f"Peer Standing: {peer_bench}", 10, "REG"),
    ]

    if sync_report and sync_report.get("match_percentage") is not None:
        lines.append(
            (f"Works24 Profile Sync Match: {sync_report['match_percentage']}% ({sync_report.get('header_badge', '')})", 10, "BOLD")
        )

    lines.append(("", 9, "REG"))
    lines.append(("1. 7-PILLAR DIAGNOSTIC SCORECARD (26 CHECKS)", 12, "BOLD"))
    lines.append(("-" * 92, 9, "REG"))

    for pillar in quality_report.get("pillars", []):
        lines.append(
            (f"[{pillar['percentage']}%] {pillar['title']} ({pillar['score']}/{pillar['max_score']} pts)", 10, "BOLD")
        )
        for chk in pillar.get("checks", []):
            status_tag = chk["status"]
            summary = f"   - [{status_tag}] {chk['label']} ({chk['score']}/{chk['max_score']}): {chk['finding']}"
            for wrapped in textwrap.wrap(summary, width=92):
                lines.append((wrapped, 9, "REG"))
            if chk.get("recommendation") and status_tag != "PASS":
                for wrapped in textwrap.wrap(f"       Fix: {chk['recommendation']}", width=90):
                    lines.append((wrapped, 9, "REG"))

    rewrites = quality_report.get("bullet_rewrites", [])
    if rewrites:
        lines.append(("", 9, "REG"))
        lines.append(("2. AI QUANTIFIED BULLET REWRITE SUGGESTIONS", 12, "BOLD"))
        lines.append(("-" * 92, 9, "REG"))
        for idx, rw in enumerate(rewrites, start=1):
            for w in textwrap.wrap(f"{idx}. Before: {rw.get('original_bullet', '')}", width=92):
                lines.append((w, 9, "REG"))
            for w in textwrap.wrap(f"   After : {rw.get('improved_bullet', '')}", width=92):
                lines.append((w, 9, "BOLD"))
            for w in textwrap.wrap(f"   Why   : {rw.get('reason', '')}", width=92):
                lines.append((w, 8, "REG"))
            lines.append(("", 6, "REG"))

    lines.append(("-" * 92, 9, "REG"))
    lines.append(("Powered by Works24 Pulse (works24.in) - VAM Capital Advisors Private Limited", 8, "REG"))

    # Paginate into 52 lines per A4 page
    page_chunks = [lines[i : i + 50] for i in range(0, len(lines), 50)] or [[("No report data.", 10, "REG")]]

    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Helvetica, 4: Helvetica-Bold
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    page_obj_nums = [5 + i * 2 for i in range(len(page_chunks))]
    kids_str = " ".join(f"{n} 0 R" for n in page_obj_nums)
    objects.append(f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_chunks)} >>".encode("latin-1"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    for chunk in page_chunks:
        stream_cmds = ["BT", "/F2 12 Tf", "42 795 Td"]
        y_cursor = 795
        for text_val, font_size, style in chunk:
            font_ref = "/F2" if style == "BOLD" else "/F1"
            step = font_size + 4
            stream_cmds.append(f"{font_ref} {font_size} Tf")
            stream_cmds.append(f"({_pdf_escape(text_val)}) Tj")
            stream_cmds.append(f"0 -{step} Td")
            y_cursor -= step
        stream_cmds.append("ET")
        raw_stream = "\n".join(stream_cmds).encode("latin-1")
        content_obj_num = len(objects) + 2
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_obj_num} 0 R >>".encode(
                "latin-1"
            )
        )
        objects.append(
            f"<< /Length {len(raw_stream)} >>\nstream\n".encode("latin-1") + raw_stream + b"\nendstream"
        )

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for idx, obj_bytes in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode("latin-1"))
        buf.extend(obj_bytes)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(buf)