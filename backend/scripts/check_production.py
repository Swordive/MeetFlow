"""Checks the production settings before you start (or after you change .env). Exit code 0 = fine.

    docker compose -f docker-compose.prod.yml run --rm api python scripts/check_production.py
"""
import os
import sys

os.environ["APP_ENV"] = "production"  # check as production even if the shell says otherwise

from app.config import Settings  # noqa: E402


def main() -> int:
    s = Settings()
    problems = s.production_problems()
    for name, value in (("LLM_PROVIDER", s.llm_provider), ("WHISPER_PROVIDER", s.whisper_provider), ("DIARIZATION_PROVIDER", s.diarization_provider)):
        if value == "mock":
            problems.append(f"{name}=mock is refused in production")
    if s.mail_backend.lower() == "log":
        print("note: MAIL_BACKEND=log, so no e-mail is sent (codes and assignments only appear in the log)")
    if not s.openai_api_key and s.llm_provider == "openai":
        problems.append("LLM_PROVIDER=openai needs OPENAI_API_KEY")
    if problems:
        print("Not ready for production:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("Production settings look fine.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
