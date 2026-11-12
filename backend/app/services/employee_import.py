"""CSV import. Columns: employee_code, full_name, email (required); department, designation, manager_email."""
import csv
import io
import uuid

from pydantic import BaseModel, EmailStr, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Department, Employee, User
from app.models.enums import EmployeeStatus
from app.schemas.employee import ImportResult, ImportRowError
from app.services.audit_service import audit
from app.services.auth_service import normalise_email
from app.services.employee_service import _check_manager
from app.services.errors import ServiceError

REQUIRED = {"employee_code", "full_name", "email"}
MAX_ROWS = 5000
MAX_BYTES = 2 * 1024 * 1024


class CsvRow(BaseModel):
    employee_code: str = Field(min_length=1, max_length=50)
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    department: str | None = Field(default=None, max_length=150)
    designation: str | None = Field(default=None, max_length=150)
    manager_email: EmailStr | None = None


def parse_csv(content: bytes) -> tuple[list[tuple[int, CsvRow]], list[ImportRowError]]:
    """Pure function (no database): returns valid rows with their line numbers, plus row errors."""
    if len(content) > MAX_BYTES:
        raise ServiceError(413, "CSV file is too large (max 2 MB).")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ServiceError(422, "CSV must be UTF-8 encoded.") from None
    reader = csv.DictReader(io.StringIO(text))
    headers = {h.strip().lower() for h in (reader.fieldnames or [])}
    missing = REQUIRED - headers
    if missing:
        raise ServiceError(422, f"CSV is missing required columns: {', '.join(sorted(missing))}")

    rows: list[tuple[int, CsvRow]] = []
    errors: list[ImportRowError] = []
    seen_emails: set[str] = set()
    seen_codes: set[str] = set()
    for line_no, raw in enumerate(reader, start=2):  # line 1 is the header
        if line_no - 1 > MAX_ROWS:
            raise ServiceError(422, f"CSV has more than {MAX_ROWS} rows.")
        cleaned = {
            (k or "").strip().lower(): (v or "").strip() or None for k, v in raw.items() if k is not None
        }
        try:
            row = CsvRow(**{k: v for k, v in cleaned.items() if k in CsvRow.model_fields})
        except ValidationError as exc:
            msg = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            errors.append(ImportRowError(row=line_no, error=msg))
            continue
        email = normalise_email(row.email)
        if email in seen_emails or row.employee_code in seen_codes:
            errors.append(ImportRowError(row=line_no, error="Duplicate email or employee_code within the file."))
            continue
        seen_emails.add(email)
        seen_codes.add(row.employee_code)
        rows.append((line_no, row))
    return rows, errors


async def import_employees(db: AsyncSession, actor: User, content: bytes, dry_run: bool, ip: str | None) -> ImportResult:
    rows, errors = parse_csv(content)
    created = updated = 0
    dept_cache: dict[str, Department] = {}
    applied: list[tuple[int, CsvRow, Employee]] = []

    async def department_for(name: str | None) -> uuid.UUID | None:
        if not name:
            return None
        key = name.lower()
        if key not in dept_cache:
            found = (
                await db.execute(select(Department).where(func.lower(Department.name) == key, Department.deleted_at.is_(None)))
            ).scalar_one_or_none()
            if found is None:
                found = Department(name=name)
                db.add(found)
                await db.flush()
            dept_cache[key] = found
        return dept_cache[key].id

    for line_no, row in rows:
        email = normalise_email(row.email)
        by_code = (await db.execute(select(Employee).where(Employee.employee_code == row.employee_code))).scalar_one_or_none()
        by_email = (await db.execute(select(Employee).where(func.lower(Employee.email) == email))).scalar_one_or_none()
        if by_code and by_email and by_code.id != by_email.id:
            errors.append(ImportRowError(row=line_no, error="employee_code and email belong to different existing employees."))
            continue
        existing = by_code or by_email
        if existing is not None and existing.deleted_at is not None:
            errors.append(ImportRowError(row=line_no, error="This employee was deleted; restore it manually first."))
            continue
        dept_id = await department_for(row.department)
        if existing is None:
            emp = Employee(
                employee_code=row.employee_code, full_name=row.full_name, email=email,
                designation=row.designation, department_id=dept_id, status=EmployeeStatus.ACTIVE,
            )
            db.add(emp)
            created += 1
        else:
            emp = existing
            emp.employee_code = row.employee_code
            emp.full_name = row.full_name
            emp.email = email
            emp.designation = row.designation
            emp.department_id = dept_id
            updated += 1
        await db.flush()
        applied.append((line_no, row, emp))

    # Second pass: managers can only be resolved once every row exists.
    for line_no, row, emp in applied:
        if not row.manager_email:
            continue
        mgr = (
            await db.execute(
                select(Employee).where(
                    func.lower(Employee.email) == normalise_email(row.manager_email), Employee.deleted_at.is_(None)
                )
            )
        ).scalar_one_or_none()
        if mgr is None:
            errors.append(ImportRowError(row=line_no, error=f"Manager {row.manager_email} not found (row imported without manager)."))
        elif mgr.id == emp.id:
            errors.append(ImportRowError(row=line_no, error="Employee cannot be their own manager."))
        else:
            try:
                await _check_manager(db, emp.id, mgr.id)
            except ServiceError as exc:
                errors.append(ImportRowError(row=line_no, error=exc.detail))
                continue
            emp.manager_id = mgr.id
            await db.flush()

    result = ImportResult(
        dry_run=dry_run, created=created, updated=updated,
        skipped=len({e.row for e in errors}), errors=sorted(errors, key=lambda e: e.row),
    )
    if dry_run:
        await db.rollback()
    else:
        await audit(
            db, "employee.csv_import", actor_id=actor.id, ip=ip,
            details={"created": created, "updated": updated, "errors": len(errors)},
        )
        await db.commit()
    return result
