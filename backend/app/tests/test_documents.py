import datetime as dt
import io

from app.services.document_service import DocumentError, render_docx, render_html, render_pdf
from app.services.mom_context import MoMAction, build_mom_context, format_duration

NOW = dt.datetime(2026, 11, 13, 10, 0, tzinfo=dt.UTC)


def make_ctx(**over):
    base = dict(
        organisation="Acme Ltd", title="Project Alpha sync", scheduled_start=dt.datetime(2026, 11, 2, 4, 30, tzinfo=dt.UTC),
        tz_name="Asia/Kolkata", duration_seconds=3725, participants=["Anita Rao", "Rahul Sharma"], agenda=["Project status"],
        summary="Hardware delivery is pending.", topics=[("Hardware", "Delivery is pending."), ("Testing", None)],
        discussion_points=["Backup power was raised."], decisions=["Testing begins after hardware delivery."],
        other_outcomes=[("Disagreement", "When to start testing")],
        actions=[MoMAction("Confirm hardware delivery", "Rahul Sharma", "Thursday 5 November 2026", "NORMAL", "Assigned"),
                 MoMAction("Order cables", "Unassigned", "Not specified", "LOW", "Needs clarification", "assignee unresolved")],
        pending=["Who will investigate backup power?"], next_meeting=None, generated_at=NOW,
    )
    base.update(over)
    return build_mom_context(**base)


def test_missing_information_is_marked_not_specified():
    ctx = make_ctx(summary=None, participants=[], scheduled_start=None, duration_seconds=None)
    assert ctx.summary == ctx.next_meeting == ctx.date_text == ctx.duration_text == "Not specified"
    assert ctx.participants == ["Not specified"]


def test_dates_use_the_organisation_timezone():
    assert "10:00 (Asia/Kolkata)" in make_ctx().date_text and "Monday 2 November 2026" in make_ctx().date_text
    assert format_duration(3725) == "1 h 02 min" and format_duration(65) == "1 min 05 s"


def test_html_contains_content_and_escapes_user_text():
    html = render_html(make_ctx(title="<script>alert(1)</script>", summary="a & b <b>x</b>")).decode()
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert "a &amp; b &lt;b&gt;x&lt;/b&gt;" in html
    for needle in ("Confirm hardware delivery", "Rahul Sharma", "Needs clarification", "Not specified", "Key decisions"):
        assert needle in html


def test_unknown_template_name_falls_back_to_default():
    assert b"Key decisions" in render_html(make_ctx(), template_name="does-not-exist")


def test_custom_html_template_is_used(tmp_path):
    (tmp_path / "acme.html.j2").write_text("<h1>ACME {{ ctx.title }}</h1>")
    assert render_html(make_ctx(), "acme", tmp_path) == b"<h1>ACME Project alpha sync</h1>".replace(b"alpha", b"Alpha")


def test_docx_opens_and_has_the_sections():
    from docx import Document

    doc = Document(io.BytesIO(render_docx(make_ctx())))
    text = "\n".join(p.text for p in doc.paragraphs)
    for needle in ("Project Alpha sync", "Executive summary", "Key decisions", "Testing begins after hardware delivery."):
        assert needle in text
    cells = [c.text for row in doc.tables[0].rows for c in row.cells]
    assert "Confirm hardware delivery" in cells and "Rahul Sharma" in cells


def test_docx_survives_control_characters():
    from docx import Document

    Document(io.BytesIO(render_docx(make_ctx(summary="bad\x00char\x0b here"))))


def test_pdf_is_generated_and_handles_special_characters():
    pdf = render_pdf(make_ctx(summary="R&D <review> of Zoë's plan", title="Q&A: <b>bold</b>"))
    assert pdf.startswith(b"%PDF") and len(pdf) > 1500


def test_pdf_with_no_actions_or_decisions():
    pdf = render_pdf(make_ctx(actions=[], decisions=[], other_outcomes=[], pending=[], topics=[], discussion_points=[], agenda=[]))
    assert pdf.startswith(b"%PDF")
