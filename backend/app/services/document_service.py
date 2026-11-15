"""Renders a MoMContext to HTML, DOCX and PDF. No database or settings imports (easy to test).

Organisation templates: put `<name>.html.j2` and/or `<name>.docx` in a custom template folder; the built-in
`default` is used for anything missing. Everything user-supplied is escaped (HTML autoescape, XML escape for PDF)."""
import io
import re
from pathlib import Path
from xml.sax.saxutils import escape

from jinja2 import ChoiceLoader, Environment, FileSystemLoader, TemplateNotFound

from app.services.mom_context import MoMContext

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "templates" / "mom"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class DocumentError(Exception):
    """A document could not be generated. Not retryable without a fix."""


def _clean(text: str) -> str:
    return _CONTROL.sub("", text or "")


def _loaders(custom_dir: Path | None) -> ChoiceLoader:
    dirs = [str(custom_dir)] if custom_dir and Path(custom_dir).is_dir() else []
    return ChoiceLoader([FileSystemLoader(d) for d in dirs] + [FileSystemLoader(str(BUILTIN_DIR))])


def _safe_template_name(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]{1,50}", name or "") else "default"


def render_html(ctx: MoMContext, template_name: str = "default", custom_dir: Path | None = None) -> bytes:
    template_name = _safe_template_name(template_name)
    env = Environment(loader=_loaders(custom_dir), autoescape=True)
    try:
        template = env.get_template(f"{template_name}.html.j2")
    except TemplateNotFound:
        template = env.get_template("default.html.j2")
    return template.render(ctx=ctx).encode("utf-8")


def render_docx(ctx: MoMContext, template_name: str = "default", custom_dir: Path | None = None) -> bytes:
    from docx import Document

    template_name = _safe_template_name(template_name)
    base = Path(custom_dir) / f"{template_name}.docx" if custom_dir else None
    doc = Document(str(base)) if base and base.is_file() else Document()

    def heading(text: str, level: int = 1):
        doc.add_heading(_clean(text), level)

    def bullets(items: list[str]):
        for item in items:
            try:
                doc.add_paragraph(_clean(item), style="List Bullet")
            except KeyError:  # a custom template without that style
                doc.add_paragraph("• " + _clean(item))

    doc.add_heading(_clean(ctx.title), 0)
    if ctx.organisation:
        doc.add_paragraph(_clean(ctx.organisation))
    for label, value in (("Date and time", ctx.date_text), ("Duration", ctx.duration_text),
                         ("Participants", ", ".join(ctx.participants))):
        p = doc.add_paragraph()
        p.add_run(f"{label}: ").bold = True
        p.add_run(_clean(value))

    heading("Agenda")
    bullets(ctx.agenda) if ctx.agenda else doc.add_paragraph(_clean("Not specified"))
    heading("Executive summary")
    doc.add_paragraph(_clean(ctx.summary))
    heading("Discussion summary")
    for topic, summary in ctx.topics:
        p = doc.add_paragraph()
        p.add_run(_clean(topic)).bold = True
        if summary:
            p.add_run(": " + _clean(summary))
    bullets(ctx.discussion_points)
    if not ctx.topics and not ctx.discussion_points:
        doc.add_paragraph("Not specified")
    heading("Key decisions")
    bullets(ctx.decisions) if ctx.decisions else doc.add_paragraph("No confirmed decisions were recorded.")
    if ctx.other_outcomes:
        heading("Proposals and disagreements", 2)
        bullets([f"{label}: {text}" for label, text in ctx.other_outcomes])

    heading("Action items")
    if ctx.actions:
        table = doc.add_table(rows=1, cols=5)
        try:
            table.style = "Table Grid"
        except KeyError:
            pass
        for cell, text in zip(table.rows[0].cells, ("Task", "Assigned to", "Deadline", "Priority", "Status")):
            cell.text = text
            for run in cell.paragraphs[0].runs:
                run.bold = True
        for a in ctx.actions:
            row = table.add_row().cells
            status = a.status + (f" ({a.note})" if a.note else "")
            for cell, text in zip(row, (a.title, a.assignee, a.deadline, a.priority, status)):
                cell.text = _clean(text)
    else:
        doc.add_paragraph("No action items were identified.")

    heading("Pending issues")
    bullets(ctx.pending) if ctx.pending else doc.add_paragraph("None recorded.")
    heading("Next meeting")
    doc.add_paragraph(_clean(ctx.next_meeting))
    doc.add_paragraph(_clean(f"Generated automatically on {ctx.generated_at}. Review before circulating."))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


_FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")


def _pdf_fonts() -> tuple[str, str]:
    """DejaVu (when installed) covers far more characters than the built-in Helvetica."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    regular, bold = _FONT_DIR / "DejaVuSans.ttf", _FONT_DIR / "DejaVuSans-Bold.ttf"
    if regular.is_file() and bold.is_file():
        if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("DejaVu", str(regular)))
            pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(bold)))
            pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold", italic="DejaVu", boldItalic="DejaVu-Bold")
        return "DejaVu", "DejaVu-Bold"
    return "Helvetica", "Helvetica-Bold"


def render_pdf(ctx: MoMContext, template_name: str = "default", custom_dir: Path | None = None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font, bold = _pdf_fonts()
    styles = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=styles["BodyText"], fontName=font, fontSize=10, leading=14)
    small = ParagraphStyle("small", parent=body, fontSize=8.5, textColor=colors.grey)
    h1 = ParagraphStyle("h1", parent=body, fontName=bold, fontSize=20, leading=24, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=body, fontName=bold, fontSize=13, leading=16, spaceBefore=12, spaceAfter=4)
    cell = ParagraphStyle("cell", parent=body, fontSize=8.5, leading=11)

    def p(text: str, style=body) -> Paragraph:
        return Paragraph(escape(_clean(text)).replace("\n", "<br/>"), style)

    def bullets(items: list[str], empty: str):
        return [Paragraph("• " + escape(_clean(i)), body) for i in items] or [p(empty)]

    story = [p(ctx.title, h1)]
    if ctx.organisation:
        story.append(p(ctx.organisation, small))
    story += [Spacer(1, 4 * mm)]
    for label, value in (("Date and time", ctx.date_text), ("Duration", ctx.duration_text), ("Participants", ", ".join(ctx.participants))):
        story.append(Paragraph(f"<b>{escape(label)}:</b> {escape(_clean(value))}", body))

    story += [p("Agenda", h2)] + bullets(ctx.agenda, "Not specified")
    story += [p("Executive summary", h2), p(ctx.summary), p("Discussion summary", h2)]
    for topic, summary in ctx.topics:
        story.append(Paragraph(f"<b>{escape(_clean(topic))}</b>" + (f": {escape(_clean(summary))}" if summary else ""), body))
    story += bullets(ctx.discussion_points, "") if ctx.discussion_points else ([] if ctx.topics else [p("Not specified")])
    story += [p("Key decisions", h2)] + bullets(ctx.decisions, "No confirmed decisions were recorded.")
    if ctx.other_outcomes:
        story += [p("Proposals and disagreements", h2)] + bullets([f"{a}: {b}" for a, b in ctx.other_outcomes], "")

    story.append(p("Action items", h2))
    if ctx.actions:
        rows = [[Paragraph(f"<b>{h}</b>", cell) for h in ("Task", "Assigned to", "Deadline", "Priority", "Status")]]
        for a in ctx.actions:
            status = a.status + (f" ({a.note})" if a.note else "")
            rows.append([p(x, cell) for x in (a.title, a.assignee, a.deadline, a.priority, status)])
        table = Table(rows, colWidths=[48 * mm, 32 * mm, 32 * mm, 18 * mm, 44 * mm], repeatRows=1)
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(table)
    else:
        story.append(p("No action items were identified."))

    story += [p("Pending issues", h2)] + bullets(ctx.pending, "None recorded.")
    story += [p("Next meeting", h2), p(ctx.next_meeting), Spacer(1, 6 * mm),
              p(f"Generated automatically on {ctx.generated_at}. Review before circulating.", small)]

    buf = io.BytesIO()
    try:
        SimpleDocTemplate(buf, pagesize=A4, title=_clean(ctx.title), leftMargin=18 * mm, rightMargin=18 * mm,
                          topMargin=18 * mm, bottomMargin=18 * mm).build(story)
    except Exception as exc:
        raise DocumentError(f"PDF generation failed: {exc.__class__.__name__}") from None
    return buf.getvalue()


RENDERERS = {"HTML": render_html, "DOCX": render_docx, "PDF": render_pdf}
EXTENSIONS = {"HTML": "html", "DOCX": "docx", "PDF": "pdf"}
MEDIA_TYPES = {
    "HTML": "text/html; charset=utf-8", "PDF": "application/pdf",
    "DOCX": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
