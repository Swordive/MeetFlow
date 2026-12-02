"""E-mail wording (stdlib only). Every user-supplied value is HTML-escaped in the HTML part."""
from dataclasses import dataclass
from html import escape

NOT_SPECIFIED = "Not specified"


@dataclass
class AssignmentEmail:
    employee_name: str
    task_title: str
    description: str | None
    deadline_text: str
    priority: str
    project_name: str | None
    meeting_title: str
    meeting_date_text: str
    excerpt: str | None
    dashboard_url: str
    assigned_by_name: str | None = None
    organisation: str = ""
    ack_url: str | None = None  # one-click acknowledge link (optional)


@dataclass
class ReminderEmail:
    recipient_name: str
    task_title: str
    deadline_text: str
    kind: str  # before | on | after
    offset_hours: int
    dashboard_url: str
    meeting_title: str
    assignee_name: str | None = None  # set when the recipient is a manager
    status: str = ""


@dataclass
class TaskEscalationEmail:
    recipient_name: str
    recipient_role: str
    assignee_name: str
    task_title: str
    deadline_text: str
    task_status: str
    escalation_label: str
    escalation_reason: str
    dashboard_url: str
    priority: str = "NORMAL"


def _first_name(full_name: str) -> str:
    return (full_name or "").strip().split(" ")[0] or "there"


def _wrap(title: str, rows: list[tuple[str, str]], intro: str, link: str, excerpt: str | None = None, ack_link: str | None = None) -> str:
    cells = "".join(
        f'<tr><td style="padding:4px 12px 4px 0;color:#5b6675;vertical-align:top">{escape(k)}</td>'
        f'<td style="padding:4px 0">{escape(v)}</td></tr>' for k, v in rows)
    quote = (f'<blockquote style="margin:12px 0;padding:8px 12px;border-left:3px solid #c5ccd6;color:#3b4552">{escape(excerpt)}</blockquote>'
             if excerpt else "")
    ack = (f'<p><a href="{escape(ack_link, quote=True)}" style="display:inline-block;padding:8px 16px;background:#1f6feb;color:#fff;'
           f'text-decoration:none;border-radius:6px">Acknowledge this task</a></p>') if ack_link else ""
    return (f'<div style="font-family:system-ui,Segoe UI,Arial,sans-serif;font-size:14px;color:#1b2430;max-width:640px">'
            f'<p>{escape(intro)}</p><table style="border-collapse:collapse">{cells}</table>{quote}{ack}'
            f'<p><a href="{escape(link, quote=True)}">Open your task dashboard</a></p></div>')


def build_assignment_email(d: AssignmentEmail) -> tuple[str, str, str]:
    where = d.project_name or d.meeting_title
    subject = f"New Task Assigned \u2013 {where}"
    rows = [("Task", d.task_title), ("Description", d.description or NOT_SPECIFIED), ("Deadline", d.deadline_text or NOT_SPECIFIED),
            ("Priority", d.priority), ("Project", d.project_name or NOT_SPECIFIED),
            ("Meeting", f"{d.meeting_title} ({d.meeting_date_text})")]
    if d.assigned_by_name:
        rows.append(("Assigned by", d.assigned_by_name))
    phrase = where if where.strip().lower().endswith("meeting") else f"{where} meeting"
    intro = f"Hello {_first_name(d.employee_name)}, during the {phrase} you were assigned the following task."
    text = [f"Hello {_first_name(d.employee_name)},", "", f"During the {phrase}, you were assigned the following task:", ""]
    text += [f"{k}: {v}" for k, v in rows]
    if d.excerpt:
        text += ["", "From the discussion:", f'  "{d.excerpt}"']
    text += [""]
    if d.ack_url:
        text += [f"Acknowledge receipt with one click: {d.ack_url}", f"Or open your task dashboard: {d.dashboard_url}"]
    else:
        text += [f"Please acknowledge receipt through your task dashboard: {d.dashboard_url}"]
    text += ["", "Regards,", d.organisation or "MeetFlow"]
    return subject, "\n".join(text), _wrap(subject, rows, intro, d.dashboard_url, d.excerpt, d.ack_url)


def _when(kind: str, offset_hours: int) -> str:
    if kind == "before":
        hours = -offset_hours
        return f"due in {hours // 24} day(s)" if hours % 24 == 0 else f"due in {hours} hours"
    if kind == "on":
        return "due today"
    return "overdue"


def build_reminder_email(d: ReminderEmail) -> tuple[str, str, str]:
    when = _when(d.kind, d.offset_hours)
    if d.assignee_name:  # manager copy
        subject = f"Overdue task: {d.task_title} ({d.assignee_name})"
        intro = f"Hello {_first_name(d.recipient_name)}, a task assigned to {d.assignee_name} is {when}."
    else:
        subject = {"before": "Reminder", "on": "Due today", "after": "Overdue"}[d.kind] + f": {d.task_title}"
        intro = f"Hello {_first_name(d.recipient_name)}, this task is {when}."
    rows = [("Task", d.task_title), ("Deadline", d.deadline_text), ("Meeting", d.meeting_title)]
    if d.status:
        rows.append(("Status", d.status))
    text = [intro, ""] + [f"{k}: {v}" for k, v in rows] + ["", f"Task dashboard: {d.dashboard_url}"]
    return subject, "\n".join(text), _wrap(subject, rows, intro, d.dashboard_url)


def build_task_escalation_email(d: TaskEscalationEmail) -> tuple[str, str, str]:
    """Build a manager/administrator escalation message from validated task fields."""
    subject = f"Task escalation: {d.task_title}"
    intro = (
        f"Hello {_first_name(d.recipient_name)}, MeetFlow is escalating a task assigned to "
        f"{d.assignee_name}. {d.escalation_reason}"
    )
    rows = [
        ("Task", d.task_title),
        ("Assigned to", d.assignee_name),
        ("Deadline", d.deadline_text),
        ("Current status", d.task_status),
        ("Priority", d.priority),
        ("Escalation", d.escalation_label),
        ("Recipient role", d.recipient_role.replace("_", " ").title()),
    ]
    text = [intro, "", *[f"{key}: {value}" for key, value in rows], "",
            f"Review this task in MeetFlow: {d.dashboard_url}", "",
            "This is an automated escalation. Completing or cancelling the task stops later stages; changing its assignment or deadline recalculates the applicable escalation cycle."]
    return subject, "\n".join(text), _wrap(subject, rows, intro, d.dashboard_url)
