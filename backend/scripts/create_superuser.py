"""Create (or promote) the first Super Administrator.

Run inside the api container:
    docker compose run --rm api python scripts/create_superuser.py you@company.com
The password is prompted for and never stored in shell history or logs.
"""
import asyncio
import getpass
import sys

sys.path.insert(0, "/app")

from sqlalchemy import func, select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models import User  # noqa: E402
from app.models.enums import Role  # noqa: E402
from app.utils.security import hash_password, password_policy_errors  # noqa: E402


async def main(email: str) -> None:
    email = email.strip().lower()
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    errors = password_policy_errors(password)
    if errors:
        sys.exit("; ".join(errors))
    async with SessionLocal() as db:
        user = (await db.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()
        if user is None:
            user = User(email=email, hashed_password=hash_password(password), role=Role.SUPER_ADMIN,
                        is_active=True, is_verified=True)
            db.add(user)
            print(f"Created Super Administrator {email}")
        else:
            user.role = Role.SUPER_ADMIN
            user.is_active = True
            user.is_verified = True
            user.deleted_at = None
            user.hashed_password = hash_password(password)
            print(f"Promoted existing user {email} to Super Administrator")
        await db.commit()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/create_superuser.py <email>")
    asyncio.run(main(sys.argv[1]))
