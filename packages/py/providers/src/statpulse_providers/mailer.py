"""Envoi des e-mails transactionnels (docs/adr/0014-e-mails-transactionnels.md).

SMTP générique (STARTTLS) : Brevo, Resend ou Postmark fournissent un accès SMTP, sans
dépendance à un SDK. Sans `SMTP_HOST`, rien ne part : l'absence est journalisée sans
l'adresse du destinataire (pas de donnée personnelle dans les logs). Les tests injectent un
faux (`create_app(mailer=...)`). Partagé par l'API (liens par e-mail) et le worker (alertes
d'exploitation, docs/adr/0015) ; l'appel externe passe par ce paquet (règle 5).
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

from statpulse_core.settings import Settings
from statpulse_providers.errors import ProviderError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str


class Mailer(Protocol):
    async def send(self, email: Email) -> None: ...


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def configured(self) -> bool:
        return bool(self.settings.smtp_host and self.settings.email_from)

    def _send_sync(self, email: Email) -> None:
        s = self.settings
        message = EmailMessage()
        message["From"] = s.email_from
        message["To"] = email.to
        message["Subject"] = email.subject
        message.set_content(email.text)
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            if s.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if s.smtp_username:
                password = s.smtp_password.get_secret_value() if s.smtp_password else ""
                smtp.login(s.smtp_username, password)
            smtp.send_message(message)

    async def send(self, email: Email, *, strict: bool = False) -> None:
        """Envoie l'e-mail. Un échec est journalisé, ou levé en `ProviderError` si `strict`
        (alertes d'exploitation : l'appelant doit savoir si le message est parti)."""
        if not self.configured:
            if strict:
                raise ProviderError("SMTP non configuré")
            log.warning("e-mail non envoyé (SMTP non configuré) : %s", email.subject)
            return
        try:
            await asyncio.to_thread(self._send_sync, email)
        except (OSError, smtplib.SMTPException) as exc:
            # jamais l'adresse ni le contenu (lien à usage unique) dans les logs
            log.error("échec d'envoi d'e-mail (%s) : %s", email.subject, type(exc).__name__)
            if strict:
                raise ProviderError(f"échec d'envoi d'e-mail : {type(exc).__name__}") from None


@dataclass
class OutboxMailer:
    """Faux pour les tests : garde les e-mails « envoyés »."""

    sent: list[Email] = field(default_factory=list)

    async def send(self, email: Email) -> None:
        self.sent.append(email)
