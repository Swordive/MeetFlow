import pytest

from app.utils.totp import code_for_counter, generate_secret, matching_counter, provisioning_uri


def test_rfc6238_sha1_six_digit_vector_at_59_seconds():
    # RFC 6238 test secret: ASCII "12345678901234567890", Base32 encoded.
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert code_for_counter(secret, 1) == "287082"


def test_totp_verification_accepts_adjacent_clock_step_and_rejects_wrong_code():
    secret = generate_secret()
    counter = 123456
    code = code_for_counter(secret, counter)
    assert matching_counter(secret, code, at_time=counter * 30) == counter
    assert matching_counter(secret, code, at_time=(counter + 1) * 30) == counter
    assert matching_counter(secret, "not-a-code", at_time=counter * 30) is None
    assert matching_counter(secret, "0000000", at_time=counter * 30) is None


def test_provisioning_uri_contains_account_and_issuer_parameters():
    uri = provisioning_uri("ABC234", "person@example.com", "MeetFlow")
    assert uri.startswith("otpauth://totp/")
    assert "secret=ABC234" in uri and "issuer=MeetFlow" in uri
    assert "algorithm=SHA1" in uri and "digits=6" in uri and "period=30" in uri
