"""Sécurité du back-office : TOTP (RFC 6238), chiffrement du secret TOTP, jetons de session.

Bibliothèque standard pour le TOTP (HMAC-SHA1, 30 s, 6 chiffres : le format de toutes les
applications d'authentification) ; AES-GCM (`cryptography`) pour le secret stocké en base.
Partagé par l'API (connexion) et la CLI (création des comptes).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import urllib.parse
from datetime import UTC, datetime

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

TOTP_PERIOD = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1  # un pas avant ou après : tolère un décalage d'horloge de 30 s
ISSUER = "StatPulse admin"
MIN_KEY_LENGTH = 32
MIN_PASSWORD_LENGTH = 12


class AdminKeyMissing(Exception):
    """ADMIN_SECRET_KEY absente ou trop courte."""


def new_totp_secret() -> str:
    """Secret TOTP en base32 (160 bits), à saisir ou scanner dans l'application."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def totp_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**TOTP_DIGITS).zfill(TOTP_DIGITS)


def current_step(now: datetime | None = None) -> int:
    moment = now or datetime.now(UTC)
    return int(moment.timestamp()) // TOTP_PERIOD


def match_totp(secret: str, code: str, last_step: int, now: datetime | None = None) -> int | None:
    """Pas du code s'il est valide et plus récent que le dernier accepté (anti-rejeu)."""
    code = code.strip().replace(" ", "")
    if len(code) != TOTP_DIGITS or not code.isdigit():
        return None
    step = current_step(now)
    for candidate in range(step - TOTP_WINDOW, step + TOTP_WINDOW + 1):
        if candidate > last_step and hmac.compare_digest(totp_at(secret, candidate), code):
            return candidate
    return None


def provisioning_uri(secret: str, email: str) -> str:
    """Adresse `otpauth://` (QR code) pour l'application d'authentification."""
    label = urllib.parse.quote(f"{ISSUER}:{email}")
    query = urllib.parse.urlencode(
        {"secret": secret, "issuer": ISSUER, "digits": TOTP_DIGITS, "period": TOTP_PERIOD}
    )
    return f"otpauth://totp/{label}?{query}"


def _aes(key_material: str | None) -> AESGCM:
    if not key_material or len(key_material) < MIN_KEY_LENGTH:
        raise AdminKeyMissing(f"ADMIN_SECRET_KEY doit faire au moins {MIN_KEY_LENGTH} caractères")
    return AESGCM(hashlib.sha256(key_material.encode("utf-8")).digest())


def seal_secret(secret: str, key_material: str | None) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + _aes(key_material).encrypt(nonce, secret.encode("ascii"), b"totp")


def open_secret(sealed: bytes, key_material: str | None) -> str:
    return _aes(key_material).decrypt(sealed[:12], sealed[12:], b"totp").decode("ascii")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def relay_signature(secret: str, ip: str) -> str:
    """Signature de l'adresse du visiteur transmise par le relais du site (HMAC-SHA256)."""
    return hmac.new(secret.encode(), f"statpulse:admin-relay:{ip}".encode(), "sha256").hexdigest()


def user_ref(user_id: object) -> str:
    """Empreinte d'un identifiant de compte supprimé (aucune donnée personnelle)."""
    return hashlib.sha256(f"statpulse:deleted:{user_id}".encode()).hexdigest()
