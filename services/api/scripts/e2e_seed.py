"""Prépare une base JETABLE pour les tests de bout en bout (Playwright, CI).

Données entièrement synthétiques (CSV de test du moteur, aucune donnée fournisseur) :
- référentiel et matchs synthétiques, démo démarrée le 8/11/2024 puis avancée de 2 jours
  (pronostics publiés, jours scellés : chaîne démo vérifiable) ;
- un compte admin et un compte viewer du back-office, avec leurs secrets TOTP écrits dans
  le fichier `--out` (jamais dans le dépôt) ;
- une entité non rapprochée synthétique, à adopter depuis le back-office ;
- deux comptes de l'app avec un lien e-mail déjà émis (mot de passe oublié, suppression depuis
  le site) : seuls les jetons des liens partent dans `--out`, la base n'en garde que l'empreinte ;
- un compte de l'app avec deux retours synthétiques, dont un avec une capture dessinée par le
  script (réencodée comme le fait l'API).

Usage : `uv run alembic upgrade head` puis
`STATPULSE_MODE=demo uv run python services/api/scripts/e2e_seed.py --out <fichier.json>`
(`DATABASE_URL` et `ADMIN_SECRET_KEY` dans l'environnement). Refuse une base déjà remplie.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import json
import secrets
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "packages/py/engine/tests"))

from engine_db_support import load_fixtures, load_reference  # noqa: E402
from engine_support import FIXTURES, Synthetic  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

from statpulse_api import auth  # noqa: E402
from statpulse_api.feedback import reencode  # noqa: E402
from statpulse_core import admin_accounts, clock, demo  # noqa: E402
from statpulse_core.db import create_engine  # noqa: E402
from statpulse_core.models import EmailToken, Feedback, Team, UnmatchedEntity, User  # noqa: E402
from statpulse_core.settings import get_settings  # noqa: E402
from statpulse_engine import demo_ops  # noqa: E402

START = datetime(2024, 11, 8, 8, 0, tzinfo=UTC)


def synthetic_screenshot() -> bytes:
    """Capture dessinée (fond de l'app, barres de probabilités), réencodée comme par l'API."""
    img = Image.new("RGB", (390, 844), "#0b1020")
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((20, 120, 370, 300), radius=16, fill="#151b2e")
    for i, (width, color) in enumerate(((180, "#c8f169"), (90, "#4a5472"), (80, "#8c96b2"))):
        draw.rectangle((40, 160 + i * 40, 40 + width, 180 + i * 40), fill=color)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return reencode(buf.getvalue())


async def main() -> dict[str, dict[str, str]]:
    settings = get_settings()
    key = settings.admin_secret_key.get_secret_value() if settings.admin_secret_key else ""
    if len(key) < 32:
        raise SystemExit("ADMIN_SECRET_KEY (32 caractères au moins) est requis")
    with (FIXTURES / "synthetic_matches.csv").open(encoding="utf-8", newline="") as f:
        synth = Synthetic(list(csv.DictReader(f)))

    engine = create_engine(settings, mode="normal")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session, session.begin():
        if await session.scalar(select(func.count()).select_from(Team)):
            raise SystemExit("base déjà remplie : ce script ne sert qu'à une base jetable")
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref)
        session.add(
            UnmatchedEntity(
                provider="api_sports",
                entity_type="team",
                key="team:e2e-1",
                external_id="990001",
                name="E2E Synthetic FC",
                context={"competition": 61, "synthetic": True},
                occurrences=1,
            )
        )
        accounts: dict[str, dict[str, str]] = {}
        for role in ("admin", "viewer"):
            email = f"e2e-{role}@example.org"
            password = secrets.token_urlsafe(18)
            enrollment = admin_accounts.new_enrollment(email)
            await admin_accounts.create(
                session, email=email, password=password, role=role, enrollment=enrollment, key=key
            )
            accounts[role] = {"email": email, "password": password, "secret": enrollment.secret}
        now = clock.real_now()
        for purpose in ("reset", "delete"):
            email = f"e2e-app-{purpose}@example.org"
            password = secrets.token_urlsafe(18)
            user = User(
                email=email,
                password_hash=await auth.hash_password(password),
                country="SN",
                adult_confirmed_at=now,
            )
            session.add(user)
            await session.flush()
            token = secrets.token_urlsafe(32)
            session.add(
                EmailToken(
                    user_id=user.id,
                    purpose=purpose,
                    token_hash=hashlib.sha256(token.encode()).hexdigest(),
                    expires_at=now + timedelta(hours=6),
                )
            )
            accounts[f"app_{purpose}"] = {"email": email, "password": password, "token": token}
        tester = User(email="e2e-app-feedback@example.org", country="SN", adult_confirmed_at=now)
        session.add(tester)
        await session.flush()
        session.add_all(
            [
                Feedback(
                    user_id=tester.id,
                    message="Le score probable manque sur la fiche (retour synthétique).",
                    app_version="1.0.0 (1)",
                    platform="android",
                    created_at=now - timedelta(hours=2),
                ),
                Feedback(
                    user_id=tester.id,
                    message="Capture jointe : barres de probabilités (retour synthétique).",
                    app_version="1.0.0 (1)",
                    platform="ios",
                    screenshot=synthetic_screenshot(),
                    screenshot_consent_at=now,
                    created_at=now,
                ),
            ]
        )
    await engine.dispose()

    demo_engine = create_engine(settings, mode="demo")
    demo_sessions = async_sessionmaker(demo_engine, expire_on_commit=False)
    async with demo_sessions() as session, session.begin():
        await demo.start(session, START)
    done = await demo_ops.advance(demo_sessions, timedelta(days=2))
    if not (done["published"] > 0 and done["sealed"] >= 1):
        raise SystemExit(f"démo incomplète (rien de publié ou de scellé) : {done}")
    clock.set_clock(clock.SystemClock())
    await demo_engine.dispose()

    return accounts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out: Path = parser.parse_args().out
    created = asyncio.run(main())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(created), encoding="utf-8")
    print(f"base e2e prête ; comptes écrits dans {out}")
