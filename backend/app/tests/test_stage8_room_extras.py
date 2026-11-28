import datetime as dt
from types import SimpleNamespace as P

from app.services import room_logic as rl
from app.services.calendar_logic import build_ics, escape_text, fold

T0 = dt.datetime(2026, 11, 21, 10, 0, tzinfo=dt.UTC)


def person(name, first=None, joined=None, left=None, seconds=0.0, role="PARTICIPANT"):
    return P(identity=f"emp-{name}", display_name=name, role=role, employee_id=None, first_joined_at=first, joined_at=joined, left_at=left,
             seconds_present=seconds, notice_accepted_at=T0)


def test_attendance_adds_up_all_stays_and_counts_people_still_inside_to_the_end():
    now = T0 + dt.timedelta(hours=1)
    rows = rl.attendance_rows([
        person("Rahul", first=T0 + dt.timedelta(minutes=5), joined=None, left=T0 + dt.timedelta(minutes=30), seconds=600 + 300),  # two stays: 10 + 5 min
        person("Anita", first=T0, joined=T0, left=None),                                                                         # still inside
        person("Priya"),                                                                                                        # token issued, never connected
    ], ended_at=T0 + dt.timedelta(minutes=40), now=now)
    by_name = {r["name"]: r for r in rows}
    assert by_name["Rahul"]["minutes_present"] == 15.0 and by_name["Rahul"]["attended"] and not by_name["Rahul"]["present_now"]
    assert by_name["Anita"]["minutes_present"] == 40.0 and not by_name["Anita"]["present_now"]  # the meeting has ended
    assert by_name["Priya"]["attended"] is False and by_name["Priya"]["minutes_present"] == 0.0
    assert [r["name"] for r in rows] == ["Anita", "Rahul", "Priya"]  # in order of arrival, never-joined last


def test_a_running_meeting_counts_up_to_now():
    rows = rl.attendance_rows([person("Anita", first=T0, joined=T0, left=None)], ended_at=None, now=T0 + dt.timedelta(minutes=12))
    assert rows[0]["minutes_present"] == 12.0 and rows[0]["present_now"]


def test_csv_neutralises_spreadsheet_formulas_in_names():
    assert rl.csv_safe("=HYPERLINK(\"http://evil\")") == "'=HYPERLINK(\"http://evil\")" and rl.csv_safe("+1") == "'+1" and rl.csv_safe("Rahul") == "Rahul"
    rows = rl.attendance_rows([person("=cmd|' /C calc'!A0", first=T0, joined=T0)], ended_at=T0 + dt.timedelta(minutes=1), now=T0)
    text = rl.attendance_csv(rows)
    assert text.splitlines()[0].startswith("Name,Role") and "'=cmd" in text and "\n=cmd" not in text


def test_health_is_ok_unless_something_is_definitely_broken():
    assert rl.health_ok([("a", True, ""), ("b", None, "unknown")])
    assert not rl.health_ok([("a", True, ""), ("b", False, "broken")])


def test_calendar_text_is_escaped_and_long_lines_are_folded_safely():
    assert escape_text("a,b;c\\d\ne") == "a\\,b\\;c\\\\d\\ne"
    lines = fold("DESCRIPTION:" + "é" * 100)
    assert all(len(line.encode("utf-8")) <= 75 for line in lines) and lines[1].startswith(" ")
    assert "".join([lines[0]] + [l[1:] for l in lines[1:]]) == "DESCRIPTION:" + "é" * 100  # nothing lost, no character split


def test_ics_has_the_fields_calendars_need():
    ics = build_ics(uid="meeting-1@x", summary="Sprint, review", description="Join: http://x/m/1\nBring notes", start=T0,
                    end=T0 + dt.timedelta(minutes=45), url="http://x/m/1", now=T0)
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    for expected in ("UID:meeting-1@x", "DTSTART:20261121T100000Z", "DTEND:20261121T104500Z", "SUMMARY:Sprint\\, review", "URL:http://x/m/1", "TRIGGER:-PT10M"):
        assert expected in ics
    assert "\r\n" in ics and "\n" not in ics.replace("\r\n", "")
