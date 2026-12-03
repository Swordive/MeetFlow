"""Load a small demo organisation and a scripted meeting, so every endpoint has something to show.

Run inside the api container (safe to repeat; existing demo records are left alone):
    docker compose exec api python scripts/seed_demo.py
    docker compose exec api python scripts/seed_demo.py --password "Demo-Pass-2026"
    docker compose exec api python scripts/seed_demo.py --password "Demo-Pass-2026" --reset-passwords   (also fixes existing demo logins)

It creates: 3 departments, 6 employees (two are called Rahul on purpose), a manager login and two employee
logins, one project, and one meeting with a ready transcript (speakers already mapped). The meeting is left at
UPLOADED; start the analysis with  POST /meetings/{id}/process  and body  {"from_stage": "ANALYZING"}.
Refuses to run in production, or when MAIL_BACKEND is not "log" (demo addresses must never be e-mailed).
"""
import argparse
import asyncio
import datetime as dt
import hashlib
import secrets
import sys
import uuid
import wave

sys.path.insert(0, "/app")

from sqlalchemy import select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.demo import sample_data as demo  # noqa: E402
from app.models import (  # noqa: E402
    AudioFile, Department, Employee, Meeting, MeetingParticipant, Project, ProjectMember, TranscriptSegment, User,
)
from app.models.enums import EmployeeStatus, MeetingSource, ProcessingStatus, Role  # noqa: E402
from app.utils.security import hash_password, password_policy_errors  # noqa: E402
from app.utils.storage import LocalStorage, get_storage  # noqa: E402


def silent_wav(seconds: float, tag: bytes) -> bytes:
    """A valid 16 kHz mono WAV of near-silence; `tag` makes its hash unique so duplicate detection never trips."""
    import io

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        noise = (hashlib.sha256(tag).digest() * 8)[:200]
        w.writeframes(noise + b"\x00" * (int(seconds * 16000) * 2 - len(noise)))
    return buf.getvalue()


async def main(password: str | None, reset_passwords: bool = False, fresh: bool = False) -> None:
    settings = get_settings()
    if settings.is_production:
        sys.exit("Refusing to seed demo data in production.")
    if settings.mail_backend != "log":
        sys.exit(f"Refusing to seed: MAIL_BACKEND is '{settings.mail_backend}'. Use MAIL_BACKEND=log so demo addresses are never e-mailed.")
    generated = password is None
    password = password or ("Demo-" + secrets.token_urlsafe(9) + "9a")
    errors = password_policy_errors(password)
    if errors:
        sys.exit("; ".join(errors))

    async with SessionLocal() as db:
        depts: dict[str, Department] = {}
        for name in demo.DEPARTMENTS:
            row = (await db.execute(select(Department).where(Department.name == name))).scalar_one_or_none()
            if row is None:
                row = Department(name=name)
                db.add(row)
            depts[name] = row
        await db.flush()

        emps: dict[str, Employee] = {}
        for key, code, name, email, designation, dept, _mgr, _role in demo.EMPLOYEES:
            row = (await db.execute(select(Employee).where(Employee.employee_code == code))).scalar_one_or_none()
            if row is None:
                row = Employee(employee_code=code, full_name=name, email=email, designation=designation,
                               department_id=depts[dept].id, status=EmployeeStatus.ACTIVE)
                db.add(row)
            elif row.email != email:
                row.email = email  # an earlier version used a domain the login form rejects
            emps[key] = row
        await db.flush()
        for e in demo.EMPLOYEES:
            key, manager_key = e[0], e[6]
            if manager_key:
                emps[key].manager_id = emps[manager_key].id

        users: dict[str, User] = {}
        created_users = []
        fixed_users: list[str] = []
        reset_users: list[str] = []
        for e in demo.EMPLOYEES:
            key, email, role = e[0], e[3], e[7]
            if not role:
                continue
            row = (await db.execute(select(User).where((User.email == email) | (User.employee_id == emps[key].id)))).scalars().first()
            if row is not None and row.email != email:
                row.email = email  # keep the existing password; only the address changes
                fixed_users.append(email)
            if row is None:
                row = User(email=email, hashed_password=hash_password(password), role=Role(role), is_active=True,
                           is_verified=True, employee_id=emps[key].id)
                db.add(row)
                created_users.append((email, role))
            elif reset_passwords and row.email.endswith("@demo.example.com"):
                # Only the demo accounts (never a real address). Makes the demo login work whatever password they were created with.
                row.hashed_password = hash_password(password)
                row.is_active, row.is_verified = True, True
                reset_users.append(email)
            users[key] = row
        await db.flush()

        project = (await db.execute(select(Project).where(Project.code == demo.PROJECT["code"]))).scalar_one_or_none()
        if project is None:
            project = Project(name=demo.PROJECT["name"], code=demo.PROJECT["code"], department_id=depts[demo.PROJECT["department"]].id)
            db.add(project)
            await db.flush()
            db.add_all([ProjectMember(project_id=project.id, employee_id=emps[k].id) for k in demo.PROJECT["members"]])

        existing = (await db.execute(select(Meeting).where(Meeting.title == demo.MEETING_TITLE, Meeting.deleted_at.is_(None)))).scalar_one_or_none()
        if existing is not None and fresh:
            # Retire the old demo meeting (its tasks may have been completed in earlier runs) and build a clean one dated today.
            existing.deleted_at = dt.datetime.now(dt.UTC)
            await db.flush()
            existing = None
        if existing is not None:
            await db.commit()
            print(f"Demo meeting already exists: {existing.id}")
            meeting = existing
        else:
            now = dt.datetime.now(dt.UTC)
            seconds = len(demo.SCRIPT) * demo.SECONDS_PER_LINE
            meeting = Meeting(
                title=demo.MEETING_TITLE, description="Scripted demo meeting loaded by scripts/seed_demo.py",
                scheduled_start=now - dt.timedelta(hours=1), timezone=settings.default_timezone, duration_seconds=seconds,
                source=MeetingSource.UPLOAD, organiser_id=emps["anita"].id, created_by_user_id=users["anita"].id,
                project_id=project.id, department_id=depts["Engineering"].id, recording_consent_confirmed=True, recording_consent_at=now,
                status=ProcessingStatus.UPLOADED)
            db.add(meeting)
            await db.flush()
            db.add_all([MeetingParticipant(meeting_id=meeting.id, employee_id=emps[k].id) for k in demo.PARTICIPANTS])

            labels = {k: f"speaker_{i + 1:02d}" for i, k in enumerate(dict.fromkeys(s for s, _ in demo.SCRIPT))}
            for i, (who, text) in enumerate(demo.SCRIPT):
                start = i * demo.SECONDS_PER_LINE
                db.add(TranscriptSegment(
                    meeting_id=meeting.id, segment_index=i, start_time=start, end_time=start + demo.SECONDS_PER_LINE - 0.5,
                    original_text=text, language="en", speaker_label=labels[who], employee_id=emps[who].id,
                    speaker_match_confidence=1.0, speaker_match_method="manual", speaker_manually_set=True))

            storage = get_storage()
            key = LocalStorage.new_key(f"audio/{meeting.id}", "wav")
            data = silent_wav(seconds, meeting.id.bytes)
            storage.write_bytes(key, data)
            db.add(AudioFile(meeting_id=meeting.id, storage_key=key, original_filename="demo-meeting-silent.wav", content_type="audio/wav",
                             size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), duration_seconds=seconds,
                             sample_rate=16000, channels=1, uploaded_by_user_id=users["anita"].id))
            await db.commit()
            print(f"Created demo meeting: {meeting.id}")

    print("\nDemo organisation is ready.")
    if created_users:
        print(f"Logins created (password: {password}{'  <- generated, shown once' if generated else ''}):")
        for email, role in created_users:
            print(f"  {role:<9} {email}")
    else:
        print("Logins already existed; passwords unchanged.")
    if reset_users:
        print(f"Passwords reset to the one given for: {', '.join(reset_users)}")
    if fixed_users:
        print("Addresses corrected on existing logins (same passwords as before): " + ", ".join(fixed_users))
    print(f"\nNext: log in as anita.rao@demo.example.com, then POST /api/v1/meetings/{meeting.id}/process with body\n"
          '  {"from_stage": "ANALYZING"}\nand watch GET /api/v1/meetings/<id>/status (or the WebSocket /meetings/<id>/events).')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--password", help="Password for the demo logins (default: generated and printed once)")
    parser.add_argument("--reset-passwords", action="store_true",
                        help="Also set this password on demo logins that already exist (needs --password; @demo.example.com accounts only)")
    parser.add_argument("--fresh", action="store_true",
                        help="Replace the demo meeting with a new one dated now, so earlier runs' tasks and dates do not carry over")
    args = parser.parse_args()
    if args.reset_passwords and not args.password:
        sys.exit("--reset-passwords needs --password.")
    asyncio.run(main(args.password, args.reset_passwords, args.fresh))
