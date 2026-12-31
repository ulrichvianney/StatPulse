"""Jetons Sign in with Apple : échange du code d'autorisation, révocation à la suppression.

Apple exige qu'une app qui propose Sign in with Apple révoque l'autorisation de la personne quand
son compte est supprimé (règles de l'App Store, suppression de compte). À la connexion, l'app
transmet le code d'autorisation d'Apple avec le jeton d'identité ; l'API l'échange contre un
jeton de rafraîchissement (`/auth/token`), gardé dans `auth_identities`, puis le révoque
(`/auth/revoke`) à la suppression du compte, quelle qu'en soit l'origine (app, site, back-office).

Chaque appel s'authentifie par un `client_secret` : un JWT ES256 signé avec la clé « Sign in with
Apple » du compte Apple Developer (`APPLE_TEAM_ID`, `APPLE_KEY_ID`,
`APPLE_SIGNIN_PRIVATE_KEY`). Sans cette clé, la connexion fonctionne, sans révocation. Une clé
incomplète ou illisible arrête l'API au démarrage (`AppleConfigError`, message sans la clé) :
mal saisie, elle ferait sinon échouer chaque échange. Un échec chez Apple ne bloque ni la
connexion ni la suppression : il est journalisé, sans jeton ni code.
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any, Protocol

import httpx
import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from statpulse_core.clock import real_now
from statpulse_core.settings import Settings

log = logging.getLogger(__name__)

APPLE = "https://appleid.apple.com"  # hôte et audience du client_secret
SECRET_TTL = timedelta(minutes=5)
# appel fait pendant la transaction de connexion ou de suppression : 5 s par étape (connexion,
# envoi, réponse)
TIMEOUT = httpx.Timeout(5.0)
_ERROR = re.compile(r"^[a-z_]{1,64}$")


class AppleTokenError(Exception):
    """Échange ou révocation refusés, ou Apple injoignable (message sans jeton ni code)."""


class AppleConfigError(Exception):
    """Clé Sign in with Apple incomplète ou illisible (message sans la clé)."""


def private_key_pem(raw: str) -> str:
    """Contenu du fichier `.p8`, tel que collé dans `.env` : PEM complet, PEM sur une ligne avec
    des `\\n`, ou corps seul. Rendu en PEM (lignes de 64 caractères)."""
    body = re.sub(r"-----(BEGIN|END) PRIVATE KEY-----", "", raw.replace("\\n", "\n"))
    body = "".join(body.split())
    if not body or not re.fullmatch(r"[A-Za-z0-9+/]+=*", body):
        raise AppleConfigError(
            "APPLE_SIGNIN_PRIVATE_KEY illisible : contenu du fichier .p8 attendu"
        )
    lines = "\n".join(body[i : i + 64] for i in range(0, len(body), 64))
    return f"-----BEGIN PRIVATE KEY-----\n{lines}\n-----END PRIVATE KEY-----\n"


def signin_key(raw: str) -> str:
    """PEM d'une clé EC P-256 (ES256), seule forme des clés Sign in with Apple."""
    pem = private_key_pem(raw)
    try:
        key = serialization.load_pem_private_key(pem.encode("ascii"), password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        key = None
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise AppleConfigError(
            "APPLE_SIGNIN_PRIVATE_KEY illisible : clé EC P-256 attendue (fichier .p8 de la clé"
            " Sign in with Apple)"
        )
    return pem


class AppleTokens(Protocol):
    @property
    def configured(self) -> bool: ...

    async def exchange(self, client_id: str, code: str) -> str: ...

    async def revoke(self, client_id: str, refresh_token: str) -> None: ...


class AppleTokenClient:
    """Client de `appleid.apple.com` (hôte remplaçable en répétition : `APPLE_AUTH_URL`)."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.team_id = settings.apple_team_id.strip()
        self.key_id = settings.apple_key_id.strip()
        raw = settings.apple_signin_private_key
        given = {
            "APPLE_TEAM_ID": bool(self.team_id),
            "APPLE_KEY_ID": bool(self.key_id),
            "APPLE_SIGNIN_PRIVATE_KEY": bool(raw and raw.get_secret_value().strip()),
        }
        if any(given.values()) and not all(given.values()):
            missing = ", ".join(name for name, ok in given.items() if not ok)
            raise AppleConfigError(f"clé Sign in with Apple incomplète : {missing} manquant")
        self._key = (
            signin_key(raw.get_secret_value())
            if raw and given["APPLE_SIGNIN_PRIVATE_KEY"]
            else None
        )
        self.base = (settings.apple_auth_url or APPLE).rstrip("/")
        try:
            url: httpx.URL | None = httpx.URL(self.base)
        except httpx.InvalidURL:
            url = None
        if url is None or url.scheme not in ("http", "https") or not url.host:
            raise AppleConfigError("APPLE_AUTH_URL invalide : adresse http(s) attendue")
        self.transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.team_id and self.key_id and self._key)

    def client_secret(self, client_id: str) -> str:
        if not (self.team_id and self.key_id and self._key):
            raise AppleTokenError("révocation Sign in with Apple non configurée")
        now = real_now()
        claims = {
            "iss": self.team_id,
            "iat": int(now.timestamp()),
            "exp": int((now + SECRET_TTL).timestamp()),
            "aud": APPLE,
            "sub": client_id,
        }
        try:
            return jwt.encode(claims, self._key, algorithm="ES256", headers={"kid": self.key_id})
        except (ValueError, TypeError, jwt.PyJWTError) as exc:
            raise AppleTokenError(f"client_secret non signé ({type(exc).__name__})") from None

    async def _post(self, path: str, data: dict[str, str]) -> httpx.Response:
        try:
            async with httpx.AsyncClient(
                base_url=self.base, timeout=TIMEOUT, transport=self.transport
            ) as client:
                response = await client.post(path, data=data)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise AppleTokenError(f"Apple injoignable ({type(exc).__name__})") from exc
        if response.status_code != 200:
            raise AppleTokenError(f"Apple a répondu {response.status_code} ({_error(response)})")
        return response

    async def exchange(self, client_id: str, code: str) -> str:
        """Code d'autorisation (usage unique, 5 minutes) -> jeton de rafraîchissement."""
        response = await self._post(
            "/auth/token",
            {
                "client_id": client_id,
                "client_secret": self.client_secret(client_id),
                "code": code,
                "grant_type": "authorization_code",
            },
        )
        try:
            body = response.json()
        except ValueError as exc:
            raise AppleTokenError("réponse d'Apple illisible") from exc
        token = body.get("refresh_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token or len(token) > 1024:
            raise AppleTokenError("réponse d'Apple sans jeton de rafraîchissement")
        return token

    async def revoke(self, client_id: str, refresh_token: str) -> None:
        await self._post(
            "/auth/revoke",
            {
                "client_id": client_id,
                "client_secret": self.client_secret(client_id),
                "token": refresh_token,
                "token_type_hint": "refresh_token",
            },
        )


def _error(response: httpx.Response) -> str:
    """Code d'erreur d'Apple (`invalid_grant`…), jamais le corps entier."""
    try:
        body: Any = response.json()
    except ValueError:
        return "sans détail"
    code = body.get("error") if isinstance(body, dict) else None
    return code if isinstance(code, str) and _ERROR.match(code) else "sans détail"
