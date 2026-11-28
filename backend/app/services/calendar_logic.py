"""A minimal iCalendar (.ics) file for a meeting (stdlib only), so it can be added to Google, Outlook or Apple calendars."""
import datetime as dt


def escape_text(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")


def fold(line: str) -> list[str]:
    """Lines may be at most 75 bytes; longer ones continue on the next line after a space, never splitting a multi-byte character."""
    data, out, current = line.encode("utf-8"), [], b""
    for char in line:
        piece = char.encode("utf-8")
        limit = 75 if not out else 74  # continuation lines start with a space
        if len(current) + len(piece) > limit:
            out.append(current.decode("utf-8"))
            current = b""
        current += piece
    out.append(current.decode("utf-8"))
    return [out[0]] + [" " + part for part in out[1:]] if data else [""]


def _utc(value: dt.datetime) -> str:
    return value.astimezone(dt.UTC).strftime("%Y%m%dT%H%M%SZ")


def build_ics(*, uid: str, summary: str, description: str, start: dt.datetime, end: dt.datetime, url: str, now: dt.datetime) -> str:
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Meeting Intelligence//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        "BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{_utc(now)}", f"DTSTART:{_utc(start)}", f"DTEND:{_utc(end)}",
        f"SUMMARY:{escape_text(summary)}", f"DESCRIPTION:{escape_text(description)}", f"URL:{url}", "LOCATION:Online meeting", "STATUS:CONFIRMED",
        "BEGIN:VALARM", "TRIGGER:-PT10M", "ACTION:DISPLAY", "DESCRIPTION:Meeting starts in 10 minutes", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR",
    ]
    return "\r\n".join(part for line in lines for part in fold(line)) + "\r\n"
