"""TOTP (RFC 6238) et chiffrement du secret du back-office."""

from __future__ import annotations

import base64
from datetime import UTC, datetime

import pytest
from cryptography.exceptions import InvalidTag

from statpulse_core import admin_accounts, admin_security

# vecteur de la RFC 6238 (annexe B) : secret ASCII « 12345678901234567890 », SHA-1
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()
KEY = "c" * 40


def test_totp_matches_rfc_6238_vectors() -> None:
    # 8 chiffres dans la RFC ; 6 derniers chiffres pour le format des applications
    assert admin_security.totp_at(RFC_SECRET, 59 // 30) == "287082"
    assert admin_security.totp_at(RFC_SECRET, 1111111109 // 30) == "081804"
    assert admin_security.totp_at(RFC_SECRET, 1234567890 // 30) == "005924"


def test_codes_are_accepted_once_within_one_step() -> None:
    now = datetime(2026, 12, 26, 12, 0, 10, tzinfo=UTC)
    step = admin_security.current_step(now)
    code = admin_security.totp_at(RFC_SECRET, step)
    assert admin_security.match_totp(RFC_SECRET, code, 0, now) == step
    assert admin_security.match_totp(RFC_SECRET, f" {code[:3]} {code[3:]} ", 0, now) == step
    assert admin_security.match_totp(RFC_SECRET, code, step, now) is None  # déjà utilisé
    previous = admin_security.totp_at(RFC_SECRET, step - 1)
    assert admin_security.match_totp(RFC_SECRET, previous, 0, now) == step - 1
    too_old = admin_security.totp_at(RFC_SECRET, step - 2)
    assert admin_security.match_totp(RFC_SECRET, too_old, 0, now) is None
    assert admin_security.match_totp(RFC_SECRET, "abcdef", 0, now) is None


def test_secret_is_encrypted_and_bound_to_the_key() -> None:
    secret = admin_security.new_totp_secret()
    sealed = admin_security.seal_secret(secret, KEY)
    assert secret.encode() not in sealed
    assert admin_security.open_secret(sealed, KEY) == secret
    with pytest.raises(InvalidTag):
        admin_security.open_secret(sealed, "d" * 40)
    with pytest.raises(admin_security.AdminKeyMissing):
        admin_security.seal_secret(secret, "court")


def test_enrollment_requires_a_code_from_the_app() -> None:
    enrollment = admin_accounts.new_enrollment("ops@example.org")
    assert enrollment.uri.startswith("otpauth://totp/StatPulse%20admin%3Aops%40example.org?")
    assert f"secret={enrollment.secret}" in enrollment.uri
    step = admin_security.current_step()
    valid = {admin_security.totp_at(enrollment.secret, step + d) for d in (-1, 0, 1, 2)}
    wrong = next(c for c in ("000000", "111111", "222222", "333333", "444444") if c not in valid)
    with pytest.raises(admin_accounts.AdminAccountError):
        admin_accounts.confirm_code(enrollment, wrong)
    good = admin_security.totp_at(enrollment.secret, step)
    admin_accounts.confirm_code(enrollment, good)
    with pytest.raises(admin_accounts.AdminAccountError, match="trop court"):
        admin_accounts.check_password("court")
