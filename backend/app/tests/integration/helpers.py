"""Small builders used by the integration tests."""
import hashlib
import io
import uuid
import wave

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Employee, User
from app.models.enums import EmployeeStatus, Role
from app.utils.security import hash_password

PASSWORD = "Test-Pass-2026x"


def make_wav(seconds: float = 2.0, tag: str = "") -> bytes:
    """A valid 16 kHz mono WAV. The mock transcriber ignores the audio, but the upload and probe steps do not,
    and `tag` makes the file hash unique so duplicate detection never trips between tests."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        noise = (hashlib.sha256((tag or uuid.uuid4().hex).encode()).digest() * 8)[:200]
        w.writeframes(noise + b"\x00" * (int(seconds * 16000) * 2 - len(noise)))
    return buf.getvalue()


async def make_employee(sessions: async_sessionmaker[AsyncSession], code: str, name: str, email: str,
                        status: EmployeeStatus = EmployeeStatus.ACTIVE) -> Employee:
    async with sessions() as db:
        emp = Employee(employee_code=code, full_name=name, email=email, status=status)
        db.add(emp)
        await db.commit()
        return emp


async def make_user(sessions: async_sessionmaker[AsyncSession], email: str, role: Role = Role.EMPLOYEE,
                    employee: Employee | None = None, password: str = PASSWORD, verified: bool = True) -> User:
    async with sessions() as db:
        user = User(email=email, hashed_password=hash_password(password), role=role, is_active=True,
                    is_verified=verified, employee_id=employee.id if employee else None)
        db.add(user)
        await db.commit()
        return user


async def login_headers(client, email: str, password: str = PASSWORD) -> dict[str, str]:
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
