from io import BytesIO
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.config import settings
from app.shared.models.billing import BillingInvoice, BillingPayment


def build_tax_invoice_pdf(invoice: BillingInvoice, payment: BillingPayment, plan_name: str) -> bytes:
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )

    styles = getSampleStyleSheet()
    navy = colors.HexColor("#041E42")
    gold = colors.HexColor("#C69749")
    cream = colors.HexColor("#FBF7F0")
    slate_bg = colors.HexColor("#F6F7F9")

    title_style = ParagraphStyle(
        "InvTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=gold,
        spaceAfter=2,
    )
    sub_style = ParagraphStyle(
        "InvSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.white,
    )
    label_style = ParagraphStyle(
        "Label",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        textColor=navy,
    )
    body_style = ParagraphStyle(
        "Body",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#1E293B"),
    )

    elements = []

    # 1. VAM / Works24 Header Banner
    inv_heading = (
        "TAX INVOICE (B2B — ELIGIBLE FOR INPUT TAX CREDIT)"
        if invoice.itc_eligible
        else "TAX INVOICE (B2C)"
    )
    header_table = Table(
        [
            [
                Paragraph(f"{settings.WORKS24_BRAND_NAME}", title_style),
                Paragraph(f"<b>{inv_heading}</b>", ParagraphStyle("R", parent=sub_style, alignment=2)),
            ],
            [
                Paragraph(
                    f"Legal Entity: <b>{invoice.seller_legal_name}</b> | GSTIN: <b>{invoice.seller_gstin}</b>",
                    sub_style,
                ),
                Paragraph(
                    f"Invoice No: <b>{invoice.invoice_number}</b>",
                    ParagraphStyle("R2", parent=sub_style, alignment=2),
                ),
            ],
        ],
        colWidths=[105 * mm, 73 * mm],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), navy),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 10),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("LINEBELOW", (0, 1), (-1, 1), 2, gold),
            ]
        )
    )
    elements.append(header_table)
    elements.append(Spacer(1, 6 * mm))

    # 2. Seller (VAM) vs Buyer Details
    issued_str = invoice.issued_at.strftime("%d %b %Y") if invoice.issued_at else "—"
    buyer_gst_line = (
        f"Buyer GSTIN: <b>{invoice.buyer_gstin}</b> (B2B ITC Claimable)"
        if invoice.buyer_gstin
        else "Buyer GSTIN: <b>Unregistered (B2C — No ITC Claim)</b>"
    )

    parties_table = Table(
        [
            [
                Paragraph("<b>BILLED BY (SUPPLIER)</b>", label_style),
                Paragraph("<b>BILLED TO (RECIPIENT)</b>", label_style),
            ],
            [
                Paragraph(
                    f"<b>{invoice.seller_legal_name}</b> (Works24)<br/>"
                    f"GSTIN: {invoice.seller_gstin}<br/>"
                    f"{invoice.seller_address}<br/>"
                    f"State: {settings.WORKS24_REGISTERED_STATE} ({settings.WORKS24_REGISTERED_STATE_CODE})",
                    body_style,
                ),
                Paragraph(
                    f"<b>{invoice.buyer_legal_name}</b><br/>"
                    f"{buyer_gst_line}<br/>"
                    f"{invoice.buyer_address}<br/>"
                    f"Place of Supply: {invoice.place_of_supply_state} ({invoice.place_of_supply_code})",
                    body_style,
                ),
            ],
        ],
        colWidths=[89 * mm, 89 * mm],
    )
    parties_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), cream),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 7),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    elements.append(parties_table)
    elements.append(Spacer(1, 4 * mm))

    # 3. Payment & Order Metadata Strip
    meta_table = Table(
        [
            [
                Paragraph(f"<b>Invoice Date:</b> {issued_str}", body_style),
                Paragraph(f"<b>Payment ID:</b> {payment.payment_code}", body_style),
                Paragraph(f"<b>Gateway Ref:</b> {payment.cashfree_payment_id or payment.cashfree_order_id}", body_style),
            ]
        ],
        colWidths=[52 * mm, 58 * mm, 68 * mm],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(meta_table)
    elements.append(Spacer(1, 6 * mm))

    # 4. Line Item & Tax Breakdown Table
    line_rows = [
        [
            Paragraph("<b>Description of Service</b>", ParagraphStyle("TH", parent=label_style, textColor=colors.white)),
            Paragraph("<b>SAC</b>", ParagraphStyle("TH", parent=label_style, textColor=colors.white)),
            Paragraph("<b>Taxable (INR)</b>", ParagraphStyle("TH", parent=label_style, textColor=colors.white, alignment=2)),
            Paragraph("<b>GST %</b>", ParagraphStyle("TH", parent=label_style, textColor=colors.white, alignment=2)),
            Paragraph("<b>Total (INR)</b>", ParagraphStyle("TH", parent=label_style, textColor=colors.white, alignment=2)),
        ],
        [
            Paragraph(
                f"Works24 Recruitment Platform Subscription — <b>{plan_name}</b> ({payment.billing_cycle})",
                body_style,
            ),
            Paragraph(invoice.sac_code, body_style),
            Paragraph(f"₹{invoice.taxable_value_inr:,.2f}", ParagraphStyle("R", parent=body_style, alignment=2)),
            Paragraph("18%", ParagraphStyle("R", parent=body_style, alignment=2)),
            Paragraph(f"₹{invoice.total_inr:,.2f}", ParagraphStyle("R", parent=body_style, alignment=2)),
        ],
    ]
    item_table = Table(line_rows, colWidths=[84 * mm, 20 * mm, 26 * mm, 18 * mm, 30 * mm])
    item_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("LINEBELOW", (0, 0), (-1, 0), 1.5, gold),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                ("PADDING", (0, 0), (-1, -1), 7),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    elements.append(item_table)
    elements.append(Spacer(1, 4 * mm))

    # 5. CGST / SGST / IGST Totals Summary
    tax_rows = [
        ["Taxable Value", f"₹{invoice.taxable_value_inr:,.2f}"],
    ]
    if invoice.cgst_inr > 0 or invoice.sgst_inr > 0:
        tax_rows.append(["CGST @ 9%", f"₹{invoice.cgst_inr:,.2f}"])
        tax_rows.append(["SGST @ 9%", f"₹{invoice.sgst_inr:,.2f}"])
    else:
        tax_rows.append(["IGST @ 18%", f"₹{invoice.igst_inr:,.2f}"])
    tax_rows.append(["Grand Total Paid (INR)", f"₹{invoice.total_inr:,.2f}"])

    totals_table = Table(tax_rows, colWidths=[52 * mm, 32 * mm], hAlign="RIGHT")
    totals_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                ("FONTNAME", (0, 0), (-1, -2), "Helvetica"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), cream),
                ("TEXTCOLOR", (0, -1), (-1, -1), navy),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(totals_table)
    elements.append(Spacer(1, 8 * mm))

    # 6. Section 16 CGST Act ITC Compliance Declaration
    itc_note = (
        "<b>Input Tax Credit (ITC) Declaration:</b> This B2B Tax Invoice is issued by VAM Capital Advisors Private Limited for business recruitment services. "
        "Recipient may claim eligible Input Tax Credit under Section 16 of the Central Goods and Services Tax (CGST) Act, 2017, "
        "subject to GST return reporting and statutory compliance."
        if invoice.itc_eligible
        else "<b>B2C Tax Invoice Note:</b> Issued without recipient GSTIN. Input Tax Credit (ITC) is not claimable on B2C invoices."
    )
    elements.append(Paragraph(itc_note, body_style))
    elements.append(Spacer(1, 4 * mm))
    elements.append(
        Paragraph(
            f"This is a computer-generated tax invoice issued by <b>{invoice.seller_legal_name}</b> (Works24). No physical signature required.",
            ParagraphStyle("Foot", parent=body_style, textColor=colors.HexColor("#64748B")),
        )
    )

    doc.build(elements)
    return buffer.getvalue()