import asyncio

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.config import Settings
from app.integrations.mail_errors import MailError, MailTransientError, clean_header
from app.integrations.mailer import LogMailer, MemoryMailer, get_mailer
from app.schemas.admin import SettingsUpdate
from app.utils.crypto import decrypt_text, encrypt_text


def run(coro):
    return asyncio.run(coro)


def test_memory_mailer_records_instead_of_sending():
    mailer = MemoryMailer()
    assert run(mailer.send("a@x.com", "Hi", "body", "<p>body</p>")) == "memory-1"
    assert mailer.sent[0].to == "a@x.com" and mailer.sent[0].html == "<p>body</p>"


def test_memory_mailer_can_simulate_outages():
    mailer = MemoryMailer(fail_times=2)
    for _ in range(2):
        with pytest.raises(MailTransientError):
            run(mailer.send("a@x.com", "s", "b"))
    run(mailer.send("a@x.com", "s", "b"))
    assert len(mailer.sent) == 1
    with pytest.raises(MailError) as exc:
        run(MemoryMailer(fail_times=1, transient=False).send("a@x.com", "s", "b"))
    assert not isinstance(exc.value, MailTransientError)


def test_subject_headers_are_single_line():
    assert clean_header("Weekly sync\r\nBcc: attacker@evil.com") == "Weekly sync Bcc: attacker@evil.com"
    assert "\n" not in clean_header("a\nb") and len(clean_header("x" * 1000)) == 250


def test_mailer_factory():
    assert isinstance(get_mailer(Settings(mail_backend="log")), LogMailer)
    assert get_mailer(Settings(mail_backend="log", app_env="production")).show_body is False  # no links in production logs
    with pytest.raises(RuntimeError):
        get_mailer(Settings(mail_backend="carrier-pigeon"))


def test_log_mailer_returns_an_id():
    assert run(LogMailer(show_body=True).send("a@x.com", "s", "b")).startswith("log-")


def test_token_encryption_roundtrip_and_failures():
    settings = Settings(token_encryption_key=Fernet.generate_key().decode())
    secret = "ya29.a0-super-secret-access-token"
    sealed = encrypt_text(settings, secret)
    assert secret not in sealed and decrypt_text(settings, sealed) == secret
    with pytest.raises(ValueError):
        decrypt_text(Settings(token_encryption_key=Fernet.generate_key().decode()), sealed)  # wrong key
    with pytest.raises(RuntimeError):
        encrypt_text(Settings(token_encryption_key=""), "x")
    with pytest.raises(RuntimeError):
        encrypt_text(Settings(token_encryption_key="not-a-key"), "x")


def test_settings_validation():
    ok = SettingsUpdate(reminder_schedule_hours=[24, -48, 0, -24], high_confidence_threshold=0.9, medium_confidence_threshold=0.5,
                        mom_template="acme_2026", mom_formats=["PDF", "PDF", "HTML"], timezone="Asia/Kolkata",
                        company_vocabulary=[" FPGA ", "fpga", "PCB"], task_escalation_enabled=True,
                        unacknowledged_escalation_hours=36, overdue_escalation_hours=[168, 72], task_escalation_max_attempts=4)
    assert ok.reminder_schedule_hours == [-48, -24, 0, 24] and ok.mom_formats == ["PDF", "HTML"]
    assert ok.overdue_escalation_hours == [72, 168]
    assert ok.company_vocabulary == ["FPGA", "PCB"]
    for bad in (dict(timezone="Mars/Olympus"), dict(mom_template="../../etc/passwd"), dict(mom_formats=[]),
                dict(reminder_schedule_hours=[-24, -24]), dict(reminder_schedule_hours=[99999]),
                dict(high_confidence_threshold=0.5, medium_confidence_threshold=0.7), dict(high_confidence_threshold=1.5),
                dict(company_vocabulary=["x" * 61]), dict(company_vocabulary=["a"] * 101),
                dict(unacknowledged_escalation_hours=0), dict(overdue_escalation_hours=[72, 72]),
                dict(overdue_escalation_hours=[1]), dict(task_escalation_max_attempts=11)):
        with pytest.raises(ValidationError):
            SettingsUpdate(**bad)
