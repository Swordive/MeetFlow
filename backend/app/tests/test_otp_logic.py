import re

from app.services.otp_logic import CODE_LENGTH, codes_match, generate_code, hash_code, normalise_code


def test_codes_are_six_digits_and_vary():
    codes = {generate_code() for _ in range(50)}
    assert all(re.fullmatch(r"\d{6}", c) for c in codes)
    assert len(codes) > 40
    assert CODE_LENGTH == 6


def test_people_can_type_spaces_and_dashes():
    assert normalise_code(" 123 456 ") == "123456"
    assert normalise_code("123-456") == "123456"


def test_hash_is_tied_to_purpose_user_and_secret():
    base = hash_code("secret", "EMAIL_VERIFICATION", "user-1", "123456")
    assert codes_match(base, hash_code("secret", "EMAIL_VERIFICATION", "user-1", "123456"))
    assert not codes_match(base, hash_code("secret", "PASSWORD_RESET", "user-1", "123456"))
    assert not codes_match(base, hash_code("secret", "EMAIL_VERIFICATION", "user-2", "123456"))
    assert not codes_match(base, hash_code("other", "EMAIL_VERIFICATION", "user-1", "123456"))
    assert not codes_match(base, hash_code("secret", "EMAIL_VERIFICATION", "user-1", "123457"))
