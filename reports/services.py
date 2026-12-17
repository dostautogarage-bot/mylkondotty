"""Report data (scoped) and Excel / PDF rendering."""
import io
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from accounts.models import Role
from core.models import SiteSettings
from core.scope import collections_for, tickets_for, users_for
from core.utils import format_ticket
from dashboard import services as dash
from collection.models import Collection, Recipient
from tickets.models import Ticket, TicketStatus
from tickets.services import books_text_for

REPORT_TITLE = "Youth League Kondotty Constituency  – Operational Fund"


def _books_of(user):
    return books_text_for([user]).get(user.pk, "—") if user else "—"


def scope_label(user, as_admin=False):
    if user.role in (Role.SUPER_ADMIN, Role.ADMIN) or (as_admin and getattr(user, "has_admin_readonly", False)):
        return "All branches"
    return f"Panchayat: {user.panchayat.name}"


def build_report(user, as_admin=False):
    """Return a list of sections: ``{"title", "headers", "rows"}`` (+ summary), all scoped to ``user``."""
    is_admin_scope = user.role in (Role.SUPER_ADMIN, Role.ADMIN) or (as_admin and getattr(user, "has_admin_readonly", False))
    if is_admin_scope:
        tickets = Ticket.objects.all()
        collections = Collection.objects.all()
    else:
        tickets = tickets_for(user)
        collections = collections_for(user)
    sections = []

    # ---- Summary (Admins, like the Super Admin, see every ticket)
    if is_admin_scope:
        total = SiteSettings.current_total()
        to_admins = tickets.filter(admin__isnull=False).count()
        distributed = tickets.filter(status=TicketStatus.DISTRIBUTED).count()
        amount = collections.aggregate(t=Sum("amount"))["t"] or Decimal("0")
        summary = [
            ("Total coupons", total),
            ("Assigned to Admins", to_admins),
            ("Unallocated", total - to_admins),
            ("Distributed", distributed),
            ("Remaining (undistributed)", total - distributed),
            ("Total collection (₹)", amount),
            ("Distribution %", dash.pct(distributed, total)),
        ]
    else:
        t = dash.totals(tickets, collections)
        summary = [
            ("Scope", scope_label(user, as_admin=as_admin)),
            ("Coupons assigned", t["allocated"]),
            ("Distributed", t["distributed"]),
            ("Remaining", t["remaining"]),
            ("Total collection (₹)", t["amount"]),
            ("Distribution %", t["percent"]),
        ]
    sections.append({"title": "Summary", "headers": ["Item", "Value"], "rows": [list(r) for r in summary]})

    # ---- Allocation / performance by level
    def perf_rows(field, next_field, show_books, label_fn, extra_fn=None):
        rows = dash.performance(tickets, collections, field, next_field)
        out = []
        for r in rows:
            obj = r["obj"]
            row = [label_fn(obj)]
            if extra_fn:
                row.append(extra_fn(obj))
            if show_books:
                row.append(_books_of(obj))
            row += [r["allocated"], r["distributed"], r["remaining"], r["amount"], r["percent"]]
            out.append(row)
        return out

    tail = ["Assigned", "Issued", "Remaining", "Collected (₹)", "Issued %"]
    if is_admin_scope:
        sections.append({
            "title": "Admin-wise coupon assignment",
            "headers": ["Admin", "Books"] + tail,
            "rows": perf_rows("admin", "panchayat_coordinator", True, lambda o: o.full_name),
        })
        sections.append({
            "title": "Panchayat-wise coupon assignment",
            "headers": ["Panchayat"] + tail,
            "rows": [
                [r["obj"].name, r["allocated"], r["distributed"], r["remaining"], r["amount"], r["percent"]]
                for r in dash.performance(tickets, collections, "panchayat")
            ],
        })
    if is_admin_scope or user.role == Role.PANCHAYAT:
        sections.append({
            "title": "Area Coordinator-wise assignment",
            "headers": ["Area Coordinator", "Panchayat", "Books"] + tail,
            "rows": perf_rows(
                "panchayat_coordinator", "unit_coordinator", True,
                lambda o: o.full_name, lambda o: o.panchayat.name if o.panchayat else "",
            ),
        })
        sections.append({
            "title": "Unit Coordinator-wise assignment",
            "headers": ["Unit Coordinator", "Unit", "Panchayat", "Area Coordinator", "Books"] + tail,
            "rows": [
                [
                    r["obj"].full_name, r["obj"].unit_name, r["obj"].panchayat.name if r["obj"].panchayat else "",
                    r["obj"].parent.full_name if r["obj"].parent else "", _books_of(r["obj"]),
                    r["allocated"], r["distributed"], r["remaining"], r["amount"], r["percent"],
                ]
                for r in dash.performance(tickets, collections, "unit_coordinator")
            ],
        })

    # ---- Recipient-level details
    from core.scope import recipients_for

    recipients = (
        Recipient.objects.all() if is_admin_scope else recipients_for(user)
    ).select_related("unit_coordinator__panchayat").annotate(n=Count("collections")).order_by("name", "id")
    sections.append({
        "title": "Recipient details",
        "headers": ["Recipient", "Phone", "WhatsApp", "Coupons", "Unit", "Panchayat"],
        "rows": [
            [r.name, r.phone, r.whatsapp, r.n, r.unit_coordinator.unit_name,
             r.unit_coordinator.panchayat.name]
            for r in recipients
        ],
    })

    # ---- Coupon-level collection details
    cols = collections.select_related(
        "ticket", "recipient", "unit_coordinator__panchayat", "unit_coordinator__parent", "ticket__admin"
    ).order_by("ticket_id")
    sections.append({
        "title": "Coupon-level collection details",
        "headers": [
            "Coupon", "Book", "Recipient", "Phone", "WhatsApp", "Amount (₹)",
            "Collection date", "Unit", "Unit Coordinator",
            "Area Coordinator", "Panchayat", "Admin",
        ],
        "rows": [
            [
                format_ticket(c.ticket_id), c.ticket.book, c.recipient.name, c.recipient.phone, c.recipient.whatsapp,
                c.amount,
                c.collected_on.strftime("%d-%m-%Y"),
                c.unit_coordinator.unit_name, c.unit_coordinator.full_name,
                c.unit_coordinator.parent.full_name, c.unit_coordinator.panchayat.name,
                c.ticket.admin.full_name if c.ticket.admin else "",
            ]
            for c in cols
        ],
    })
    return sections


# ---------------------------------------------------------------- Excel
def _sheet_name(title, used):
    name = "".join(ch for ch in title if ch not in '[]:*?/\\')[:31]
    base, i = name, 1
    while name in used:
        i += 1
        name = f"{base[:28]}_{i}"
    used.add(name)
    return name


def render_excel(user, sections, as_admin=False):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    header_fill = PatternFill("solid", fgColor="1F4E79")
    for section in sections:
        ws = wb.create_sheet(_sheet_name(section["title"], used))
        ws.append([REPORT_TITLE])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([section["title"], scope_label(user, as_admin=as_admin), timezone.localtime().strftime("%d-%m-%Y %H:%M")])
        ws.append([])
        ws.append(section["headers"])
        header_row = ws.max_row
        for cell in ws[header_row]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        for row in section["rows"]:
            # Ticket numbers / phone numbers are written as text so leading zeros / "+" are kept.
            ws.append([str(v) if isinstance(v, str) else (float(v) if isinstance(v, Decimal) else v) for v in row])
        for idx, header in enumerate(section["headers"], start=1):
            width = max([len(str(header))] + [len(str(r[idx - 1])) for r in section["rows"][:300]] + [8])
            ws.column_dimensions[get_column_letter(idx)].width = min(width + 2, 50)
        ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------- PDF
_FONT_READY = {}


def _fonts():
    """Register a font that can show Malayalam text (falls back to Helvetica)."""
    if _FONT_READY:
        return _FONT_READY["name"]
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    path = settings.BASE_DIR / "static" / "fonts" / "NotoSansMalayalam-Regular.ttf"
    try:
        pdfmetrics.registerFont(TTFont("NotoMl", str(path)))
        _FONT_READY["name"] = "NotoMl"
    except Exception:  # pragma: no cover - font file missing
        _FONT_READY["name"] = "Helvetica"
    return _FONT_READY["name"]


def render_pdf(user, sections, as_admin=False):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font = _fonts()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("t", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=14)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=11)
    cell = ParagraphStyle("c", parent=styles["BodyText"], fontName=font, fontSize=6.5, leading=8)
    head = ParagraphStyle("h", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm,
        title=REPORT_TITLE,
    )
    story = [
        Paragraph(REPORT_TITLE, title_style),
        Paragraph(f"{scope_label(user, as_admin=as_admin)} &nbsp;|&nbsp; Generated {timezone.localtime().strftime('%d-%m-%Y %H:%M')}", styles["Normal"]),
        Spacer(1, 6),
    ]
    width = landscape(A4)[0] - 20 * mm
    for index, section in enumerate(sections):
        if index and len(section["rows"]) > 8:
            story.append(PageBreak())
        story.append(Paragraph(section["title"], h2))
        data = [[Paragraph(_esc(h), head) for h in section["headers"]]]
        for row in section["rows"]:
            data.append([Paragraph(_esc(v), cell) for v in row])
        if len(data) == 1:
            data.append([Paragraph("—", cell)] + [""] * (len(section["headers"]) - 1))
        table = Table(data, colWidths=[width / len(section["headers"])] * len(section["headers"]), repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E79")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F6FA")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story += [table, Spacer(1, 8)]

    def draw_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#6c757d"))
        canvas.drawString(10 * mm, 5 * mm, "System by Fanish · +91 88481 12104")
        canvas.drawRightString(landscape(A4)[0] - 10 * mm, 5 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    return buffer.getvalue()


def _esc(value):
    text = "" if value is None else str(value)
    if isinstance(value, Decimal):
        text = f"{value:,.2f}"
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
