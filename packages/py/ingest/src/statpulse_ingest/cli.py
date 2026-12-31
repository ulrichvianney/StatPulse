"""CLI de développement : `uv run statpulse ...` (jamais exposée par l'API)."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import typer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core import admin_accounts, demo, reference, server_role
from statpulse_core.clock import Mode, SystemClock, set_clock, shift_real_time
from statpulse_core.db import create_engine, create_session_factory
from statpulse_core.settings import get_settings
from statpulse_engine import backtest, demo_ops, ledger, service
from statpulse_engine.cli_support import parse_as_of, render_text
from statpulse_engine.features import FeatureError
from statpulse_engine.predictor import EngineError
from statpulse_ingest import logos, sync
from statpulse_ingest.report import build_report, format_report
from statpulse_ingest.seed import DEFAULT_ALIASES_CSV, seed_team_aliases, seed_teams
from statpulse_ingest.unmatched import (
    Adoption,
    UnmatchedError,
    adopt_all,
    adopt_team,
    list_unmatched,
    map_team,
    plan_adoptions,
    team_country_code,
)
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
demo_app = typer.Typer(help="Mode démonstration : matchs passés rejoués sur une chaîne séparée.")
app.add_typer(demo_app, name="demo")
admin_app = typer.Typer(help="Comptes du back-office (créés ici uniquement, TOTP obligatoire).")
app.add_typer(admin_app, name="admin")
logos_app = typer.Typer(help="Logos des équipes (téléchargés une fois, servis par l'API).")
app.add_typer(logos_app, name="logos")
server_app = typer.Typer(help="Rôle de la base sur le serveur : production ou démo (ADR 0020).")
app.add_typer(server_app, name="server")

Sessions = async_sessionmaker[AsyncSession]


def _run[T](
    job: Callable[[Sessions], Awaitable[T]],
    mode: Mode | None = None,
    *,
    clock: bool = True,
    piloted: bool = True,
    role_check: bool = True,
) -> T:
    """Exécute `job` sur la chaîne `mode` (défaut : STATPULSE_MODE) avec l'horloge de ce mode.

    `piloted=False` : heure du système même pendant la répétition (comptes du back-office).
    Sur le serveur, la base doit porter le rôle de la pile (docs/adr/0020), comme pour l'API et
    le worker ; `role_check=False` pour les commandes qui l'écrivent ou ne font que lire."""

    async def main() -> T:
        settings = get_settings()
        if not settings.database_url:
            typer.echo("DATABASE_URL n'est pas défini (voir .env.example).", err=True)
            raise typer.Exit(2)
        chosen: Mode = mode or settings.statpulse_mode
        if chosen == "demo" and settings.statpulse_production:
            typer.echo("Mode démo désactivé sur ce serveur (STATPULSE_MODE=production).", err=True)
            raise typer.Exit(2)
        engine = create_engine(mode=chosen)
        sessions = create_session_factory(engine)
        try:
            if role_check:
                try:
                    await server_role.ensure(engine, settings.server_role)
                except server_role.RoleError as exc:
                    typer.echo(f"Rôle de la base : {exc}", err=True)
                    raise typer.Exit(2) from exc
            if clock:
                async with sessions() as session:
                    try:
                        await demo.load_clock(
                            session, settings.model_copy(update={"statpulse_mode": chosen})
                        )
                    except demo.DemoNotStarted as exc:
                        typer.echo(str(exc), err=True)
                        raise typer.Exit(2) from exc
            elif chosen != "demo" and piloted:
                # ingestion : heure réelle (pilotée pendant la répétition locale seulement)
                demo.install_production_clock(settings)
            return await job(sessions)
        finally:
            set_clock(SystemClock())
            shift_real_time(None)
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
        status = await provider.refresh_status()  # un seul appel : il ne consomme rien
        remaining, limit = await provider._quota.remaining()  # noqa: SLF001
        active = {True: "actif", False: "inactif", None: "?"}[status.active]
        typer.echo(f"Plan détecté            : {status.plan.value} ({status.plan_name}, {active})")
        if status.ends_at:
            typer.echo(f"Fin de l'abonnement     : {status.ends_at}")
        used = "?" if status.used_today is None else status.used_today
        daily = "?" if status.limit_day is None else status.limit_day
        reserve = get_settings().provider_quota_reserve
        typer.echo(f"Requêtes (côté API)     : {used} / {daily}")
        typer.echo(f"Restant selon nos appels: {remaining} / {limit} (réserve : {reserve:.0%})")
        if status.plan is Plan.FREE:
            typer.echo("Plan gratuit : saisons 2022 à 2024, 3 pages, pas de paramètre ids.")
        else:
            first, *_, last = sync.backfill_seasons(status.plan)
            typer.echo(
                f"Plan Pro : backfill complet des saisons {last} à {first}, détail des matchs."
            )

    _run(_provider_job(job), "normal", clock=False)


@ingest_app.command("backfill")
def ingest_backfill(
    competition: Annotated[
        list[int] | None, typer.Option("--competition", "-c", help="id API-Sports (39...)")
    ] = None,
    season: Annotated[
        list[int] | None, typer.Option("--season", "-s", help="année de début (2024)")
    ] = None,
    all_: Annotated[
        bool,
        typer.Option(
            "--all",
            help=(
                "Les 7 compétitions, la saison la plus récente d'abord : 2024 à 2022 avec le plan "
                "gratuit (commande quotidienne), de la saison en cours à 2015 avec le plan Pro."
            ),
        ),
    ] = False,
) -> None:
    """Référence, matchs, détail (plan Pro), absences et stats joueurs. Reprend où il s'est arrêté.

    Le plan est lu sur le compte (/status, sans consommer de requête) avant de commencer.
    """
    if not all_ and not (competition and season):
        typer.echo("Préciser --competition et --season, ou --all.", err=True)
        raise typer.Exit(2)

    async def job(sessions: Sessions, provider: ApiSportsProvider) -> dict[str, Any]:
        await provider.refresh_status()
        if all_:
            plan = sync.full_backfill_plan(provider.plan)
        else:
            plan = [(c, s) for c in competition or [] for s in season or []]
        info = await sync.backfill_plan(sessions, provider, plan)
        info["provider_plan"] = provider.plan.value
        return info

    info = _run(_provider_job(job), "normal", clock=False)
    typer.echo(f"Plan du compte : {info.get('provider_plan', '?')}.")
    if info.get("next"):
        typer.echo(
            f"En pause (quota) avant {info['next']} : relancer après minuit UTC, rien ne sera "
            "redépensé."
        )
    else:
        typer.echo(f"Terminé : {len(info.get('completed', []))} étapes.")
    typer.echo("Voir le résultat : uv run statpulse data-report (--details avec le plan Pro)")


@logos_app.command("fetch")
def logos_fetch(
    days: Annotated[int, typer.Option("--days", min=0, max=60, help="matchs des N jours")] = 7,
    all_: Annotated[
        bool, typer.Option("--all", help="toutes les équipes connues (une fois, au départ)")
    ] = False,
    refresh: Annotated[
        bool, typer.Option("--refresh", help="retélécharge aussi les logos déjà enregistrés")
    ] = False,
    limit: Annotated[int | None, typer.Option("--limit", min=1, help="nombre maximal")] = None,
) -> None:
    """Télécharge les logos manquants (images contrôlées, jamais d'erreur enregistrée).

    Fonctionne même si le drapeau `team_logos_enabled` est désactivé : on peut remplir la table
    avant d'activer l'affichage.
    """

    async def job(sessions: Sessions, provider: ApiSportsProvider) -> logos.LogoRun:
        return await logos.sync_team_logos(
            sessions,
            provider,
            now=datetime.now(UTC),  # ingestion : heure réelle
            days=days,
            all_teams=all_,
            refresh=refresh,
            limit=limit,
        )

    run = _run(_provider_job(job), "normal", clock=False)
    typer.echo(f"Logos enregistrés : {run.stored}.")
    if run.missing:
        typer.echo(f"Sans logo valable chez le fournisseur : {len(run.missing)} équipe(s).")
    if run.stopped:
        reason = {
            "quota": "quota du fournisseur atteint",
            "rate_limited": "limite par minute du fournisseur",
            "network": "connexion coupée",
        }.get(run.stopped, run.stopped)
        typer.echo(
            f"Arrêté avant la fin ({reason}) : relancer plus tard reprend où il s'est arrêté."
        )
        raise typer.Exit(1)


@logos_app.command("status")
def logos_status_command() -> None:
    """Drapeau, logos enregistrés, équipes encore sans logo."""

    async def job(sessions: Sessions) -> dict[str, int | bool]:
        async with sessions() as session:
            return await logos.logo_status(session)

    status = _run(job, "normal", clock=False)
    typer.echo(f"Affichage (team_logos_enabled) : {'activé' if status['enabled'] else 'désactivé'}")
    typer.echo(f"Logos enregistrés              : {status['stored']}")
    typer.echo(f"Équipes sans logo              : {status['without_logo']}")


@app.command("data-report")
def data_report(
    competition: Annotated[int | None, typer.Option("--competition", "-c")] = None,
    season: Annotated[int | None, typer.Option("--season", "-s")] = None,
    strict: Annotated[
        bool, typer.Option(help="Code de sortie 1 si une porte n'est pas franchie")
    ] = False,
    details: Annotated[
        bool,
        typer.Option(
            "--details",
            help="La porte exige aussi les tirs cadrés (> 95 % des matchs terminés, plan Pro).",
        ),
    ] = False,
) -> None:
    """Couverture par compétition-saison : résultats, absences, stats joueurs, détail, doublons."""

    async def job(sessions: Sessions) -> list[Any]:
        async with sessions() as session:
            return await build_report(session, competition=competition, season=season)

    rows = _run(job, "normal", clock=False)
    typer.echo(format_report(rows, details=details))
    if strict and (not rows or not all(r.gate(details) for r in rows)):
        raise typer.Exit(1)


@seed_app.command("teams")
def seed_teams_command() -> None:
    """Crée les clubs du référentiel initial et leurs alias openfootball (idempotent)."""

    async def job(sessions: Sessions) -> tuple[int, int]:
        async with sessions() as session, session.begin():
            return await seed_teams(session)

    teams, aliases = _run(job, "normal", clock=False)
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

    r = _run(job, "normal", clock=False)
    typer.echo(f"{r.teams_created} équipe(s) et {r.aliases_created} alias API-Sports créés.")
    typer.echo(
        f"Entités non rapprochées résolues : {r.unmatched_resolved} ; restantes : "
        f"{r.unmatched_remaining}."
    )
    for conflict in r.conflicts:
        typer.echo(f"CONFLIT (non modifié) : {conflict}", err=True)
    if r.conflicts:
        raise typer.Exit(1)


RERUN_HINT = "Relancer le backfill : ce qui est en cache ne coûte aucune requête."


def _describe(plan: Adoption) -> str:
    e = plan.entity
    ctx = e.context or {}
    head = (
        f"#{e.id:<5} id={e.external_id} {e.name!r} compétition={ctx.get('competition')} "
        f"pays={team_country_code(e) or '?'} ({ctx.get('reason')}, vue {e.occurrences} fois)"
    )
    if plan.key is not None:
        return f"{head}\n       -> nouvelle équipe {plan.key}"
    similar = f" : {', '.join(plan.similar)}" if plan.similar else ""
    return f"{head}\n       -> à traiter à la main, {plan.reason}{similar}"


@unmatched_app.command("list")
def unmatched_list() -> None:
    """Équipes fournisseur sans correspondance interne, avec ce que `adopt-all` en ferait."""

    async def job(sessions: Sessions) -> tuple[list[Any], list[Adoption]]:
        async with sessions() as session:
            return await list_unmatched(session), await plan_adoptions(session)

    rows, plans = _run(job, "normal", clock=False)
    if not rows:
        typer.echo("Aucune entité non rapprochée.")
    for plan in plans:
        typer.echo(_describe(plan))
    others = len(rows) - len(plans)  # autre chose qu'une équipe avec identifiant fournisseur
    if others:
        typer.echo(f"{others} autre(s) entité(s) non rapprochée(s) (pas une équipe identifiée).")


@unmatched_app.command("adopt-all")
def unmatched_adopt_all(
    yes: Annotated[
        bool, typer.Option("--yes", help="Créer les équipes proposées (sinon : aperçu seulement).")
    ] = False,
) -> None:
    """Adopte d'un coup les clubs au pays connu qui ne ressemblent à aucune équipe connue.

    Sans --yes, n'écrit rien. Les autres (ressemblance, homonyme d'un autre pays, pays
    inconnu…) restent à traiter avec `map` ou `adopt --key`, raison à l'appui.
    """

    async def job(sessions: Sessions) -> tuple[list[Adoption], list[str]]:
        async with sessions() as session, session.begin():
            plans = await plan_adoptions(session)
            created = [t.internal_key for t in await adopt_all(session, plans)] if yes else []
            return plans, created

    try:
        plans, created = _run(job, "normal", clock=False)
    except UnmatchedError as exc:
        typer.echo(f"Rien n'est écrit : {exc}. Relancer l'aperçu.", err=True)
        raise typer.Exit(1) from exc
    except IntegrityError as exc:
        typer.echo(
            "Rien n'est écrit : une équipe ou un rattachement a été ajouté entre-temps "
            "(backfill en cours ?). Relancer l'aperçu une fois le backfill arrêté.",
            err=True,
        )
        raise typer.Exit(1) from exc
    todo = [p for p in plans if p.key is not None]
    manual = [p for p in plans if p.key is None]
    if yes:
        typer.echo(f"Équipes créées : {len(created)}")
        for key in created:
            typer.echo(f"  {key}")
    else:
        typer.echo(f"Équipes à créer : {len(todo)}")
        for plan in todo:
            typer.echo(f"  #{plan.entity.id:<5} {plan.entity.name!r} -> {plan.key}")
    typer.echo(f"À traiter à la main (map ou adopt --key) : {len(manual)}")
    for plan in manual:
        similar = f" : {', '.join(plan.similar)}" if plan.similar else ""
        typer.echo(f"  #{plan.entity.id:<5} {plan.entity.name!r}, {plan.reason}{similar}")
    if yes:
        typer.echo(RERUN_HINT)
    elif todo:
        typer.echo(
            "Aperçu seulement : rien n'est écrit. Relire la liste « Équipes à créer », puis "
            "relancer avec --yes pour les créer."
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
        key_created = _run(job, "normal", clock=False)
        typer.echo(f"Équipe créée : {key_created}. {RERUN_HINT}")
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
        key_mapped = _run(job, "normal", clock=False)
        typer.echo(f"Rattachée à {key_mapped}. {RERUN_HINT}")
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


@app.command("backtest")
def backtest_command(
    start: Annotated[
        str | None,
        typer.Option(
            "--from", help="Premier jour (AAAA-MM-JJ, UTC). Défaut : celui de la référence."
        ),
    ] = None,
    end: Annotated[
        str | None,
        typer.Option(
            "--to", help="Dernier jour inclus (AAAA-MM-JJ, UTC). Défaut : celui de la référence."
        ),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Agrégats en JSON.")] = False,
) -> None:
    """Backtest d'acceptation : le modèle C rejoué chaque lundi sur la base, comparé à la
    référence du prototype. Lecture seule ; compte rendu sur la sortie standard, avancement sur
    la sortie d'erreur."""
    try:
        ref = reference.backtest_reference()
    except reference.ReferenceMissing as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    try:
        first = date.fromisoformat(start or ref["period"]["from"])
        last = date.fromisoformat(end or ref["period"]["to"])
    except ValueError as exc:
        typer.echo(f"Date invalide : {exc}", err=True)
        raise typer.Exit(2) from exc
    if last < first:
        typer.echo(f"Période invalide : --to ({last}) avant --from ({first}).", err=True)
        raise typer.Exit(2)
    period_start = datetime(first.year, first.month, first.day, tzinfo=UTC)
    period_end = datetime(last.year, last.month, last.day, tzinfo=UTC) + timedelta(days=1)
    started = time.monotonic()

    def progress(done: int, total: int, as_of: datetime, matches: int) -> None:
        typer.echo(
            f"  entraînement du {as_of.date().isoformat()} : {matches} match(s) ({done}/{total})",
            err=True,
        )

    async def job(sessions: Sessions) -> backtest.BacktestRun:
        return await backtest.run_backtest(sessions, period_start, period_end, progress=progress)

    try:
        run = _run(job, "normal", clock=False)
        threshold = ref["all_matches"]["high_confidence"]["threshold"]
        summary = backtest.summarize(run.scored, high_confidence=threshold)
    except (backtest.BacktestError, FeatureError) as exc:
        typer.echo(f"Backtest impossible : {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Terminé en {(time.monotonic() - started) / 60:.0f} min.", err=True)
    if as_json:
        typer.echo(json.dumps(backtest.as_json(run, summary, ref), ensure_ascii=False, indent=2))
    else:
        typer.echo(backtest.render(run, summary, ref), nl=False)


CHAIN_LABEL = {"normal": "production", "demo": "démo"}


@ledger_app.command("verify")
def ledger_verify(
    chain: Annotated[
        str, typer.Option("--chain", help="normal | demo | both (défaut : les deux chaînes)")
    ] = "both",
) -> None:
    """Recalcule toute la chaîne et signale la première rupture (code 1)."""
    if chain not in ("normal", "demo", "both"):
        typer.echo("--chain doit valoir normal, demo ou both.", err=True)
        raise typer.Exit(2)
    if chain == "both" and get_settings().statpulse_production:
        chain = "normal"  # aucune chaîne démo sur un serveur de production

    async def job(sessions: Sessions) -> ledger.VerifyReport:
        async with sessions() as session:
            return await ledger.verify(session)

    broken = False
    modes: list[Mode] = ["normal", "demo"] if chain == "both" else [chain]  # type: ignore[list-item]
    for mode in modes:
        report = _run(job, mode, clock=False, role_check=False)  # lecture seule
        label = CHAIN_LABEL[mode]
        if report.ok:
            typer.echo(
                f"Journal {label} intact : {report.checked} ligne(s), "
                f"{report.sealed_days_checked} jour(s) scellé(s)."
            )
            continue
        broken = True
        typer.echo(
            f"Journal {label} : RUPTURE à la ligne {report.first_break_seq} : {report.reason} "
            f"({report.checked} ligne(s) valides avant).",
            err=True,
        )
    if broken:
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


@ledger_app.command("publish")
def ledger_publish(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Lister les jours à publier sans rien envoyer.")
    ] = False,
) -> None:
    """Publie les jours scellés de la production dans le dépôt public (LEDGER_PUBLISH_*)."""
    from statpulse_ingest import ledger_publication
    from statpulse_providers.github_ledger import LedgerPublishConflict

    async def job(sessions: Sessions) -> dict[str, Any]:
        if dry_run:
            async with sessions() as session:
                days = await ledger_publication.pending(session)
            return {"pending": [d.day.isoformat() for d in days], "published": 0}
        publisher = ledger_publication.build_publisher(get_settings())
        try:
            async with ledger_publication.publication_lock(sessions) as got:
                if not got:
                    return {"skipped": "publication déjà en cours (worker)"}
                return await ledger_publication.publish_pending(sessions, publisher)
        finally:
            await publisher.aclose()

    try:
        done = _run(job, "normal")
    except ledger_publication.PublicationDisabled as exc:
        typer.echo(f"{exc} (voir .env.example).", err=True)
        raise typer.Exit(2) from exc
    except LedgerPublishConflict as exc:
        typer.echo(f"ALERTE : {exc}. Ne rien réécrire : comparer avec ledger verify.", err=True)
        raise typer.Exit(1) from exc
    except ProviderError as exc:
        typer.echo(f"Publication impossible : {exc}", err=True)
        raise typer.Exit(1) from exc
    if dry_run:
        typer.echo(f"Jours à publier : {', '.join(done['pending']) or 'aucun'}")
        return
    typer.echo(f"Jours publiés : {done['published']} · déjà présents : {done['already_present']}")


@ledger_app.command("seal")
def ledger_seal() -> None:
    """Scelle le hash de la dernière ligne de chaque jour UTC écoulé."""

    async def job(sessions: Sessions) -> int:
        async with sessions() as session, session.begin():
            return await ledger.seal_days(session)

    typer.echo(f"{_run(job)} jour(s) scellé(s).")


def _parse_demo_start(value: str) -> datetime:
    """Date seule = 08:00 UTC ce jour-là (avant les matchs) ; sinon instant ISO (UTC)."""
    if len(value) == 10:
        return datetime.fromisoformat(value).replace(hour=8, tzinfo=UTC)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


@demo_app.command("start")
def demo_start(
    date_: Annotated[
        str, typer.Option("--date", help="Date simulée de départ (AAAA-MM-JJ = 08:00 UTC).")
    ],
    speed: Annotated[
        float, typer.Option("--speed", help="Vitesse (24 = 1 jour par heure ; 0 = manuel).")
    ] = 0.0,
) -> None:
    """Démarre l'horloge démo (la chaîne démo doit être vide ou postérieure)."""
    try:
        when = _parse_demo_start(date_)
    except ValueError as exc:
        typer.echo(f"--date invalide : {exc}", err=True)
        raise typer.Exit(2) from exc

    if speed < 0:
        typer.echo("--speed doit être positif ou nul.", err=True)
        raise typer.Exit(2)

    async def job(sessions: Sessions) -> str | None:
        return await demo_ops.start(sessions, when, speed)

    conflict = _run(job, "demo", clock=False)
    if conflict:
        typer.echo(
            f"La démo a déjà été exécutée jusqu'au {conflict} : "
            "statpulse demo reset avant de repartir plus tôt.",
            err=True,
        )
        raise typer.Exit(1)
    typer.echo(f"Démo démarrée au {when.isoformat()} (vitesse {speed:g}).")


@demo_app.command("advance")
def demo_advance(
    days: Annotated[float, typer.Option("--days", help="Jours simulés à avancer.")] = 0.0,
    hours: Annotated[float, typer.Option("--hours", help="Heures simulées à avancer.")] = 0.0,
) -> None:
    """Avance l'horloge démo et exécute, à leur heure, les tâches dues (J-1, H-45, règlement)."""
    if days < 0 or hours < 0 or days + hours == 0:
        typer.echo("Préciser une durée positive (--days et/ou --hours).", err=True)
        raise typer.Exit(2)

    async def job(sessions: Sessions) -> dict[str, Any]:
        return await demo_ops.advance(sessions, timedelta(days=days, hours=hours))

    try:
        done = _run(job, "demo")
    except demo.DemoNotStarted as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"Heure simulée : {done['now']}")
    typer.echo(
        f"Pronostics publiés : {done.get('published', 0)} · recalculs : "
        f"{done.get('superseded', 0)} remplacés, {done.get('unchanged', 0)} inchangés, "
        f"{done.get('published_late', 0)} tardifs · règlements : {done.get('settled', 0)} · "
        f"jours scellés : {done.get('sealed', 0)}"
    )
    for error in done.get("errors", [])[:10]:
        typer.echo(f"  ! {error}")


@demo_app.command("status")
def demo_status() -> None:
    """Heure simulée, avancement et contenu de la chaîne démo."""

    async def job(sessions: Sessions) -> dict[str, Any]:
        return await demo_ops.status(sessions)

    info = _run(job, "demo", clock=False)
    if not info["started"]:
        typer.echo("Démo non démarrée : statpulse demo start --date 2025-01-15")
        return
    typer.echo(f"Heure simulée      : {info['now']} (vitesse {info['speed']:g})")
    typer.echo(f"Tâches exécutées   : jusqu'au {info['processed_until']}")
    typer.echo(
        f"Chaîne démo        : {info['entries']} ligne(s), {info['predictions']} pronostic(s), "
        f"{info['settlements']} règlement(s)"
    )
    tr = info["track_record"]
    if tr["settled"]:
        typer.echo(
            f"Track record démo  : {tr['settled']} réglés · favori gagnant "
            f"{100 * tr['favourite_win_rate']:.1f} % · log loss {tr['log_loss']:.4f}"
        )


@demo_app.command("reset")
def demo_reset(
    yes: Annotated[bool, typer.Option("--yes", help="Confirmer la remise à zéro.")] = False,
) -> None:
    """Vide la chaîne démo et l'horloge démo (jamais la chaîne de production)."""
    if not yes:
        typer.echo("Ajouter --yes pour vider la chaîne démo.", err=True)
        raise typer.Exit(2)

    async def job(sessions: Sessions) -> str:
        return await demo_ops.reset(sessions)

    typer.echo(f"Chaîne démo vidée (schéma {_run(job, 'demo', clock=False)}).")


# --------------------------------------------------------------------------- serveur


@server_app.command("claim")
def server_claim(
    role: Annotated[str, typer.Option("--role", help="production | demo")],
) -> None:
    """Marque la base pour la production ou la démo (server/deploy.sh, après les migrations)."""
    if role not in server_role.ROLES:
        typer.echo("--role doit valoir production ou demo.", err=True)
        raise typer.Exit(2)
    expected = get_settings().server_role
    if expected is not None and expected != role:
        typer.echo(f"pile de {server_role.LABEL[expected]} : --role {role} refusé.", err=True)
        raise typer.Exit(2)

    async def job(sessions: Sessions) -> bool:
        async with sessions() as session, session.begin():
            return await server_role.claim(session, role)

    try:
        written = _run(job, "normal", clock=False, piloted=False, role_check=False)
    except server_role.RoleError as exc:
        typer.echo(f"Refusé : {exc}", err=True)
        raise typer.Exit(1) from exc
    label = server_role.LABEL[role]
    typer.echo(
        f"Base marquée pour la {label}." if written else f"Base de la {label} (déjà marquée)."
    )


@server_app.command("status")
def server_status(
    expect: Annotated[
        str | None,
        typer.Option("--expect", help="production | demo : code 1 si la base ne correspond pas."),
    ] = None,
    no_demo_data: Annotated[
        bool, typer.Option("--no-demo-data", help="Code 1 s'il reste une donnée de démonstration.")
    ] = False,
) -> None:
    """Rôle de la base et ce qu'elle contient (bascule de la démo vers la production)."""
    if expect is not None and expect not in server_role.ROLES:
        typer.echo("--expect doit valoir production ou demo.", err=True)
        raise typer.Exit(2)

    async def job(sessions: Sessions) -> server_role.Contents:
        async with sessions() as session:
            return await server_role.contents(session)

    seen = _run(job, "normal", clock=False, piloted=False, role_check=False)
    typer.echo(f"Rôle de la base        : {seen.role or 'non marquée'}")
    typer.echo(f"Journal de production  : {seen.production_ledger} ligne(s)")
    typer.echo(f"Comptes                : {seen.users}")
    typer.echo(f"Données de démo        : {seen.demo_total} ligne(s)")
    for table, count in seen.demo_rows.items():
        if count:
            typer.echo(f"  {table} : {count}")
    failed = False
    if expect is not None and seen.role != expect:
        typer.echo(f"!! rôle attendu : {expect}", err=True)
        failed = True
    if no_demo_data and seen.demo_total:
        typer.echo("!! il reste des données de démonstration", err=True)
        failed = True
    if failed:
        raise typer.Exit(1)


# --------------------------------------------------------------------------- back-office


def _admin_key() -> str:
    settings = get_settings()
    key = settings.admin_secret_key.get_secret_value() if settings.admin_secret_key else ""
    if len(key) < 32:
        typer.echo("ADMIN_SECRET_KEY (32 caractères minimum) doit être défini dans .env.", err=True)
        raise typer.Exit(2)
    return key


def _admin_job[T](job: Callable[[AsyncSession], Awaitable[T]]) -> T:
    async def inner(sessions: Sessions) -> T:
        async with sessions() as session, session.begin():
            return await job(session)

    try:
        return _run(inner, clock=False, piloted=False)  # comptes : heure du système
    except admin_accounts.AdminAccountError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


def _ask_password() -> str:
    password: str = typer.prompt("Mot de passe", hide_input=True, confirmation_prompt=True)
    try:
        admin_accounts.check_password(password)
    except admin_accounts.AdminAccountError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    return password


def _enroll(email: str) -> tuple[admin_accounts.Enrollment, int]:
    """Montre le secret TOTP une seule fois, puis exige un code de l'application."""
    enrollment = admin_accounts.new_enrollment(email)
    typer.echo("Ajouter ce compte dans l'application d'authentification (Google Authenticator,")
    typer.echo("1Password, Aegis…) : scanner l'adresse ci-dessous en QR code ou saisir la clé.")
    typer.echo(f"  Clé : {enrollment.secret}")
    typer.echo(f"  Adresse : {enrollment.uri}")
    typer.echo("Cette clé n'est plus affichée ensuite.")
    code: str = typer.prompt("Code à 6 chiffres affiché par l'application")
    try:
        step = admin_accounts.confirm_code(enrollment, code)
    except admin_accounts.AdminAccountError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    return enrollment, step


@admin_app.command("create")
def admin_create(
    email: Annotated[str, typer.Option("--email", help="E-mail du compte (identifiant).")],
    role: Annotated[str, typer.Option("--role", help="viewer | operator | admin")] = "admin",
) -> None:
    """Crée un compte du back-office (le premier compte se crée ainsi, sur le serveur)."""
    key = _admin_key()
    if role not in ("viewer", "operator", "admin"):
        typer.echo("--role doit valoir viewer, operator ou admin.", err=True)
        raise typer.Exit(2)
    password = _ask_password()
    enrollment, step = _enroll(email)
    admin = _admin_job(
        lambda s: admin_accounts.create(
            s,
            email=email,
            password=password,
            role=role,
            enrollment=enrollment,
            key=key,
            confirmed_step=step,
        )
    )
    typer.echo(f"Compte {admin.email} ({admin.role}) créé. Connexion : /admin du site.")


@admin_app.command("list")
def admin_list() -> None:
    """Comptes du back-office (sans secret)."""
    for a in _admin_job(admin_accounts.list_all):
        state = "désactivé" if a.disabled else "verrouillé" if a.locked_until else "actif"
        last = a.last_login_at.isoformat(timespec="minutes") if a.last_login_at else "jamais"
        typer.echo(f"{a.email:40} {a.role:9} {state:11} dernière connexion : {last}")


@admin_app.command("disable")
def admin_disable(email: Annotated[str, typer.Option("--email")]) -> None:
    """Désactive un compte et ferme ses sessions."""
    _admin_job(lambda s: admin_accounts.set_disabled(s, email, True))
    typer.echo(f"Compte {email} désactivé.")


@admin_app.command("enable")
def admin_enable(email: Annotated[str, typer.Option("--email")]) -> None:
    _admin_job(lambda s: admin_accounts.set_disabled(s, email, False))
    typer.echo(f"Compte {email} réactivé.")


@admin_app.command("role")
def admin_role(
    email: Annotated[str, typer.Option("--email")],
    role: Annotated[str, typer.Option("--role", help="viewer | operator | admin")],
) -> None:
    """Change le rôle d'un compte (ses sessions sont fermées)."""
    _admin_job(lambda s: admin_accounts.set_role(s, email, role))
    typer.echo(f"Compte {email} : rôle {role}.")


@admin_app.command("unlock")
def admin_unlock(email: Annotated[str, typer.Option("--email")]) -> None:
    """Lève le verrouillage après trop d'échecs de connexion."""
    _admin_job(lambda s: admin_accounts.unlock(s, email))
    typer.echo(f"Compte {email} déverrouillé.")


@admin_app.command("reset-totp")
def admin_reset_totp(email: Annotated[str, typer.Option("--email")]) -> None:
    """Nouveau secret TOTP (téléphone perdu) ; les sessions ouvertes sont fermées."""
    key = _admin_key()
    enrollment, step = _enroll(email)
    _admin_job(lambda s: admin_accounts.reset_totp(s, email, enrollment, key, step))
    typer.echo(f"Compte {email} : nouveau TOTP enregistré.")


@admin_app.command("password")
def admin_password(email: Annotated[str, typer.Option("--email")]) -> None:
    """Nouveau mot de passe ; les sessions ouvertes sont fermées."""
    password = _ask_password()
    _admin_job(lambda s: admin_accounts.set_password(s, email, password))
    typer.echo(f"Compte {email} : mot de passe changé.")
