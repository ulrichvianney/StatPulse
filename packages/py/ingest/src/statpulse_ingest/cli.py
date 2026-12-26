"""CLI de développement : `uv run statpulse ...` (jamais exposée par l'API)."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

import typer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core.db import create_engine, create_session_factory
from statpulse_core.settings import get_settings
from statpulse_engine import ledger, service
from statpulse_engine.cli_support import parse_as_of, render_text
from statpulse_engine.features import FeatureError
from statpulse_engine.predictor import EngineError
from statpulse_ingest import sync
from statpulse_ingest.report import build_report, format_report
from statpulse_ingest.seed import DEFAULT_ALIASES_CSV, seed_team_aliases, seed_teams
from statpulse_ingest.unmatched import UnmatchedError, adopt_team, list_unmatched, map_team
from statpulse_providers import (
    ApiSportsProvider,
    Plan,
    ProviderError,
    QuotaExceeded,
    build_api_sports,
)

app = typer.Typer(help="StatPulse : outils de développement (ingestion, qualité des données).")
provider_app = typer.Typer(help="Fournisseur de données.")
ingest_app = typer.Typer(help="Ingestion.")
unmatched_app = typer.Typer(help="Entités non rapprochées.")
seed_app = typer.Typer(help="Données initiales.")
app.add_typer(provider_app, name="provider")
app.add_typer(ingest_app, name="ingest")
app.add_typer(unmatched_app, name="unmatched")
app.add_typer(seed_app, name="seed")
ledger_app = typer.Typer(help="Journal immuable des pronostics.")
app.add_typer(ledger_app, name="ledger")

Sessions = async_sessionmaker[AsyncSession]


def _run[T](job: Callable[[Sessions], Awaitable[T]]) -> T:
    async def main() -> T:
        if not get_settings().database_url:
            typer.echo("DATABASE_URL n'est pas défini (voir .env.example).", err=True)
            raise typer.Exit(2)
        engine = create_engine()
        try:
            return await job(create_session_factory(engine))
        finally:
            await engine.dispose()

    return asyncio.run(main())


def _provider_job[T](
    job: Callable[[Sessions, ApiSportsProvider], Awaitable[T]],
) -> Callable[[Sessions], Awaitable[T]]:
    async def inner(sessions: Sessions) -> T:
        try:
            provider = build_api_sports(get_settings(), sessions)
        except RuntimeError as exc:
            typer.echo(f"{exc} : renseigner la clé dans .env (jamais dans le code).", err=True)
            raise typer.Exit(2) from exc
        try:
            return await job(sessions, provider)
        except QuotaExceeded as exc:
            typer.echo(f"Quota atteint : {exc}", err=True)
            typer.echo(
                "Le quota est remis à zéro à minuit UTC. Rien de ce qui est en cache n'est perdu.",
                err=True,
            )
            raise typer.Exit(1) from exc
        except ProviderError as exc:
            typer.echo(f"Erreur fournisseur : {exc}", err=True)
            raise typer.Exit(1) from exc
        finally:
            await provider.aclose()

    return inner


@app.callback()
def main(verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )


@provider_app.command("status")
def provider_status() -> None:
    """Plan détecté, requêtes restantes aujourd'hui, réserve."""

    async def job(sessions: Sessions, provider: ApiSportsProvider) -> None:
        body = await provider.status()  # un seul appel : il ne consomme rien
        plan = await provider.detect_plan(body)
        requests = (body.get("response") or {}).get("requests") or {}
        remaining, limit = await provider._quota.remaining()  # noqa: SLF001
        typer.echo(f"Plan détecté            : {plan.value}")
        used, daily = requests.get("current", "?"), requests.get("limit_day", "?")
        reserve = get_settings().provider_quota_reserve
        typer.echo(f"Requêtes (côté API)     : {used} / {daily}")
        typer.echo(f"Restant selon nos appels: {remaining} / {limit} (réserve : {reserve:.0%})")
        if plan is Plan.FREE:
            typer.echo("Plan gratuit : saisons 2022 à 2024, 3 pages, pas de paramètre ids.")

    _run(_provider_job(job))


@ingest_app.command("backfill")
def ingest_backfill(
    competition: Annotated[
        list[int], typer.Option("--competition", "-c", help="id API-Sports (39...)")
    ],
    season: Annotated[list[int], typer.Option("--season", "-s", help="année de début (2024)")],
) -> None:
    """Référence, matchs, absences et stats joueurs. Reprend là où il s'est arrêté."""

    async def job(sessions: Sessions, provider: ApiSportsProvider) -> dict[str, Any]:
        return await sync.backfill(sessions, provider, competition, season)

    info = _run(_provider_job(job))
    if info.get("next"):
        typer.echo(
            f"En pause (quota) avant {info['next']} : relancer demain, rien ne sera redépensé."
        )
    else:
        typer.echo(f"Terminé : {len(info.get('completed', []))} étapes.")
    typer.echo("Voir le résultat : uv run statpulse data-report")


@app.command("data-report")
def data_report(
    competition: Annotated[int | None, typer.Option("--competition", "-c")] = None,
    season: Annotated[int | None, typer.Option("--season", "-s")] = None,
    strict: Annotated[
        bool, typer.Option(help="Code de sortie 1 si une porte n'est pas franchie")
    ] = False,
) -> None:
    """Couverture par compétition-saison : résultats, absences, stats joueurs, doublons."""

    async def job(sessions: Sessions) -> list[Any]:
        async with sessions() as session:
            return await build_report(session, competition=competition, season=season)

    rows = _run(job)
    typer.echo(format_report(rows))
    if strict and (not rows or not all(r.ok for r in rows)):
        raise typer.Exit(1)


@seed_app.command("teams")
def seed_teams_command() -> None:
    """Crée les clubs du référentiel initial et leurs alias openfootball (idempotent)."""

    async def job(sessions: Sessions) -> tuple[int, int]:
        async with sessions() as session, session.begin():
            return await seed_teams(session)

    teams, aliases = _run(job)
    typer.echo(f"{teams} club(s) et {aliases} alias créés.")


@seed_app.command("team-aliases")
def seed_team_aliases_command(
    file: Annotated[Path, typer.Option(help="CSV des alias API-Sports")] = DEFAULT_ALIASES_CSV,
) -> None:
    """Crée les équipes manquantes et leurs alias API-Sports depuis data/seeds (idempotent)."""
    if not file.exists():
        typer.echo(f"Fichier introuvable : {file} (lancer depuis la racine du dépôt).", err=True)
        raise typer.Exit(2)

    async def job(sessions: Sessions) -> Any:
        async with sessions() as session, session.begin():
            return await seed_team_aliases(session, file)

    r = _run(job)
    typer.echo(f"{r.teams_created} équipe(s) et {r.aliases_created} alias API-Sports créés.")
    typer.echo(
        f"Entités non rapprochées résolues : {r.unmatched_resolved} ; restantes : "
        f"{r.unmatched_remaining}."
    )
    for conflict in r.conflicts:
        typer.echo(f"CONFLIT (non modifié) : {conflict}", err=True)
    if r.conflicts:
        raise typer.Exit(1)


@unmatched_app.command("list")
def unmatched_list() -> None:
    """Équipes fournisseur sans correspondance interne."""

    async def job(sessions: Sessions) -> list[Any]:
        async with sessions() as session:
            return await list_unmatched(session)

    rows = _run(job)
    if not rows:
        typer.echo("Aucune entité non rapprochée.")
    for e in rows:
        ctx = e.context or {}
        typer.echo(
            f"#{e.id:<4} {e.provider}/{e.entity_type} id={e.external_id} {e.name!r} "
            f"compétition={ctx.get('competition')} ({ctx.get('reason')}), vue {e.occurrences} fois"
        )


@unmatched_app.command("adopt")
def unmatched_adopt(
    entity_id: int,
    key: Annotated[str | None, typer.Option(help="clé interne PAYS:Nom (déduite sinon)")] = None,
) -> None:
    """Crée EXPLICITEMENT une nouvelle équipe pour cette entité."""

    async def job(sessions: Sessions) -> str:
        async with sessions() as session, session.begin():
            return (await adopt_team(session, entity_id, key)).internal_key

    try:
        typer.echo(f"Équipe créée : {_run(job)}. Relancer le backfill (cache : aucune requête).")
    except UnmatchedError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@unmatched_app.command("map")
def unmatched_map(entity_id: int, team_key: str) -> None:
    """Rattache cette entité à une équipe existante (clé interne PAYS:Nom)."""

    async def job(sessions: Sessions) -> str:
        async with sessions() as session, session.begin():
            return (await map_team(session, entity_id, team_key)).internal_key

    try:
        typer.echo(f"Rattachée à {_run(job)}. Relancer le backfill (cache : aucune requête).")
    except UnmatchedError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@app.command("predict")
def predict(
    fixture: Annotated[int, typer.Option("--fixture", help="Identifiant interne du match.")],
    as_of: Annotated[
        str | None,
        typer.Option(
            "--as-of",
            help="Instant ISO (UTC) ou date seule = fin de ce jour UTC. Défaut : maintenant.",
        ),
    ] = None,
    publish: Annotated[bool, typer.Option("--publish", help="Écrire dans le journal.")] = False,
    status: Annotated[str, typer.Option("--status", help="provisional | final")] = "provisional",
    supersede: Annotated[
        int | None, typer.Option("--supersede", help="Numéro de la ligne du journal remplacée.")
    ] = None,
    reason: Annotated[str | None, typer.Option("--reason", help="Motif d'une correction.")] = None,
    replay: Annotated[
        bool,
        typer.Option(
            "--replay",
            help="Publier le rejeu d'un match déjà commencé (acceptation) ; ligne marquée replay.",
        ),
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Sortie JSON complète.")] = False,
) -> None:
    """Calcule le pronostic d'un match (probabilités, score probable, explications)."""
    if status not in ("provisional", "final"):
        typer.echo("--status doit valoir provisional ou final.", err=True)
        raise typer.Exit(2)
    if supersede is not None and (not publish or not reason):
        typer.echo("--supersede exige --publish et --reason.", err=True)
        raise typer.Exit(2)
    try:
        when = parse_as_of(as_of)
    except ValueError as exc:
        typer.echo(f"--as-of invalide : {exc}", err=True)
        raise typer.Exit(2) from exc

    async def job(sessions: Sessions) -> tuple[dict[str, Any], service.Published | None]:
        async with sessions() as session, session.begin():
            computed = await service.compute(session, fixture, when, replay=replay)
            published = None
            if publish:
                published = await service.publish(
                    session,
                    computed,
                    status=status,
                    supersede_seq=supersede,
                    reason=reason,
                    replay=replay,
                )
            return computed.output, published

    try:
        output, published = _run(job)
    except (FeatureError, EngineError, service.PublishConflict, ledger.LedgerError) as exc:
        typer.echo(f"Pronostic impossible : {exc}", err=True)
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        typer.echo(render_text(output))
    if published:
        if published.already_published:
            typer.echo(f"\nDéjà publié à l'identique (ligne {published.ledger_seq} du journal).")
        else:
            typer.echo(f"\nPublié : ligne {published.ledger_seq} du journal.")


@ledger_app.command("verify")
def ledger_verify() -> None:
    """Recalcule toute la chaîne et signale la première rupture (code 1)."""

    async def job(sessions: Sessions) -> ledger.VerifyReport:
        async with sessions() as session:
            return await ledger.verify(session)

    report = _run(job)
    if report.ok:
        typer.echo(
            f"Journal intact : {report.checked} ligne(s), "
            f"{report.sealed_days_checked} jour(s) scellé(s)."
        )
        return
    typer.echo(
        f"RUPTURE à la ligne {report.first_break_seq} : {report.reason} "
        f"({report.checked} ligne(s) valides avant).",
        err=True,
    )
    raise typer.Exit(1)


@ledger_app.command("cancel")
def ledger_cancel(
    seq: Annotated[int, typer.Option("--seq", help="Ligne à annuler.")],
    reason: Annotated[str, typer.Option("--reason", help="Motif (obligatoire).")],
) -> None:
    """Annule une ligne en ajoutant une ligne `cancel` motivée (rien n'est supprimé)."""

    async def job(sessions: Sessions) -> int:
        async with sessions() as session, session.begin():
            entry = await ledger.append_cancel(session, seq, reason)
            return entry.seq

    try:
        new_seq = _run(job)
    except ledger.LedgerError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Ligne {seq} annulée par la ligne {new_seq}.")


@ledger_app.command("seal")
def ledger_seal() -> None:
    """Scelle le hash de la dernière ligne de chaque jour UTC écoulé."""

    async def job(sessions: Sessions) -> int:
        async with sessions() as session, session.begin():
            return await ledger.seal_days(session)

    typer.echo(f"{_run(job)} jour(s) scellé(s).")
