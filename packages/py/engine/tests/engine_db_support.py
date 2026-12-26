"""Outils de test PostgreSQL : charge le jeu synthétique figé dans le schéma de la base."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from engine_support import Synthetic
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.models import (
    Absence,
    Competition,
    Fixture,
    FixtureResult,
    Player,
    PlayerSeasonStat,
    Season,
    Team,
    TeamMatchStat,
)

COMPETITION_API_IDS = {"SYN1": 9001, "SYN2": 9002}


@dataclass
class Loaded:
    fixture_ids: dict[int, int]  # match_id du CSV -> fixtures.id
    team_ids: dict[str, int]
    season_ids: dict[tuple[str, int], int]
    competition_ids: dict[str, int]
    player_ids: dict[str, list[int]]  # équipe -> joueurs (GK, DEF, ATT, MID)


def aware(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


async def load_reference(session: AsyncSession, synth: Synthetic) -> Loaded:
    """Compétitions, saisons, équipes, joueurs et statistiques de saison (N-1) des joueurs."""
    comps: dict[str, int] = {}
    for key, api_id in COMPETITION_API_IDS.items():
        comp = Competition(api_sports_id=api_id, name=key, kind="league")
        session.add(comp)
        await session.flush()
        comps[key] = comp.id
    seasons: dict[tuple[str, int], int] = {}
    for key, cid in comps.items():
        for year in (2022, 2023, 2024, 2025):
            s = Season(competition_id=cid, year=year)
            session.add(s)
            await session.flush()
            seasons[(key, year)] = s.id
    teams: dict[str, int] = {}
    for name in sorted({r["home"] for r in synth.rows} | {r["away"] for r in synth.rows}):
        t = Team(internal_key=name, name=name)
        session.add(t)
        await session.flush()
        teams[name] = t.id
    players: dict[str, list[int]] = {}
    for name, tid in teams.items():
        ids = []
        for i, pos in enumerate(("Goalkeeper", "Defender", "Attacker", "Midfielder")):
            p = Player(name=f"{name}-{i}", position=pos)
            session.add(p)
            await session.flush()
            ids.append(p.id)
            for year, minutes, goals in ((2022, 3000, 2 + i), (2023, 2500 + 100 * i, 3 * i)):
                key = name.split(":")[0]
                session.add(
                    PlayerSeasonStat(
                        player_id=p.id,
                        team_id=tid,
                        season_id=seasons[(key, year)],
                        minutes=minutes,
                        goals=goals,
                        assists=i,
                        position=pos,
                    )
                )
        players[name] = ids
    await session.flush()
    return Loaded({}, teams, seasons, comps, players)


async def load_fixtures(
    session: AsyncSession,
    synth: Synthetic,
    ref: Loaded,
    *,
    before: datetime | None = None,
    after: datetime | None = None,
    unplayed: bool = False,
    match_ids: set[int] | None = None,
) -> None:
    """Insère les matchs du CSV (avec résultat, tirs cadrés et absences) dans une période."""
    for r in synth.rows:
        kick = aware(r["kickoff"])
        if match_ids is not None and int(r["match_id"]) not in match_ids:
            continue
        if (before and kick >= before) or (after and kick < after):
            continue
        comp = r["competition"]
        year = int(r["season"][:4])
        f = Fixture(
            api_sports_id=100000 + int(r["match_id"]),
            competition_id=ref.competition_ids[comp],
            season_id=ref.season_ids[(comp, year)],
            kickoff_at=kick,
            status="NS" if unplayed else "FT",
            home_team_id=ref.team_ids[r["home"]],
            away_team_id=ref.team_ids[r["away"]],
            is_neutral=bool(int(r["neutral"])),
        )
        session.add(f)
        await session.flush()
        ref.fixture_ids[int(r["match_id"])] = f.id
        if not unplayed:
            session.add(
                FixtureResult(
                    fixture_id=f.id, ft_home=int(r["home_goals"]), ft_away=int(r["away_goals"])
                )
            )
        for side, team_key in (("home", r["home"]), ("away", r["away"])):
            if r[f"{side}_sot"] != "" and not unplayed:
                session.add(
                    TeamMatchStat(
                        fixture_id=f.id,
                        team_id=ref.team_ids[team_key],
                        shots_on_target=int(r[f"{side}_sot"]),
                    )
                )
            if r[f"{side}_missing"] != "":
                # absences connues 6 jours avant le match : un joueur absent, un incertain
                gk, df_, att, _ = ref.player_ids[team_key]
                missing = int(float(r[f"{side}_missing"]))
                known_at = kick - timedelta(days=6)
                for pid, kind in ((df_, "Missing Fixture"), (att, "Questionable")):
                    if missing > 0 or kind == "Questionable":
                        session.add(
                            Absence(
                                fixture_id=f.id,
                                team_id=ref.team_ids[team_key],
                                player_id=pid,
                                type=kind,
                                first_type=kind,
                                fetched_at=known_at,
                                first_seen_at=known_at,
                            )
                        )
                if missing > 1:
                    session.add(
                        Absence(
                            fixture_id=f.id,
                            team_id=ref.team_ids[team_key],
                            player_id=gk,
                            type="Missing Fixture",
                            first_type="Missing Fixture",
                            fetched_at=known_at,
                            first_seen_at=known_at,
                        )
                    )
    await session.flush()


async def finish_fixtures(
    session: AsyncSession, synth: Synthetic, ref: Loaded, start: datetime, end: datetime
) -> None:
    """Passe en « terminés » des matchs `unplayed` : statut, résultat et tirs cadrés."""
    for r in synth.rows:
        if not (start <= aware(r["kickoff"]) < end):
            continue
        fid = ref.fixture_ids[int(r["match_id"])]
        fixture = await session.get(Fixture, fid)
        assert fixture is not None
        fixture.status = "FT"
        session.add(
            FixtureResult(
                fixture_id=fid, ft_home=int(r["home_goals"]), ft_away=int(r["away_goals"])
            )
        )
        for side, team_key in (("home", r["home"]), ("away", r["away"])):
            if r[f"{side}_sot"] != "":
                session.add(
                    TeamMatchStat(
                        fixture_id=fid,
                        team_id=ref.team_ids[team_key],
                        shots_on_target=int(r[f"{side}_sot"]),
                    )
                )
    await session.flush()
