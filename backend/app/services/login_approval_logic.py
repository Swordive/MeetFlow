"""Pure helpers for the e-mail login approval (no database, no Redis)."""
import html


def approval_email(app_name: str, link: str, ttl_minutes: int, ip: str | None, device: str | None) -> tuple[str, str]:
    subject = f"Approve your {app_name} login"
    body = (
        f"Someone just entered your {app_name} password.\n\n"
        f"To finish logging in, open this link and press Approve:\n{link}\n\n"
        f"Request came from: IP {ip or 'unknown'}, device {device or 'unknown'}.\n"
        f"The link works once and expires in {ttl_minutes} minutes.\n\n"
        "If this was not you, do not open the link, and change your password.\n"
    )
    return subject, body


def confirm_page(action_url: str, token: str) -> str:
    """Shown when the e-mail link is opened. A button is needed because mail scanners open links automatically,
    and a bare link that approved the login on open would let a scanner approve it."""
    return ("<!doctype html><meta charset=utf-8><title>Approve login</title>"
            "<body style='font-family:system-ui;margin:3rem'><h2>Approve this login?</h2>"
            "<p>Only approve if you just tried to log in.</p>"
            f"<form method=post action='{html.escape(action_url, quote=True)}'>"
            f"<input type=hidden name=token value='{html.escape(token, quote=True)}'>"
            "<button type=submit style='font-size:1.1rem;padding:.6rem 1.4rem'>Approve</button></form></body>")


def result_page(ok: bool, message: str) -> str:
    title = "Login approved" if ok else "Could not approve"
    return (f"<!doctype html><meta charset=utf-8><title>{title}</title>"
            f"<body style='font-family:system-ui;margin:3rem'><h2>{title}</h2><p>{html.escape(message)}</p></body>")
