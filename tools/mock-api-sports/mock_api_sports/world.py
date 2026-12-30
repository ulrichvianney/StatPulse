"""Le monde simulé : les réponses de la source rejouées au format du plan Pro.

- Décalage : la saison source `s` devient `s + shift_years`, toutes ses dates avancent de
  `364 x shift_years` jours (même jour de la semaine). Avec `auto`, la dernière saison de la
  source devient la saison en cours : le plan Pro a « la saison en cours ».
- Horloge : selon `now`, un match est à venir (sans score), en cours (score partiel) ou
  terminé (score et détail). Une composition est publiée `lineup_lead` avant le coup d'envoi,
  une absence `injury_lead` avant ; les statistiques de saison d'une saison en cours sont
  réduites à la part des matchs déjà joués.
- Ce que la source n'a pas (détail des matchs, compositions, cotes, effectifs) vient de
  `synth`, de façon déterministe.

Limite connue : la force des équipes qui sert aux cotes est calculée sur toute la saison
source (matchs à venir compris). C'est sans effet sur le moteur, qui n'utilise pas les cotes
(CLV interne seulement).
"""

from __future__ import annotations

import copy
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache

from mock_api_sports import synth
from mock_api_sports.source import Item, Source

FIRST_SEASON = 2015  # plan Pro : saisons depuis 2015-16
FINISHED = {"FT", "AET", "PEN"}
UNPLAYED = {"NS", "TBD"}
UNPLAYED_AFTER_MINUTES = 180  # un match « à venir » dans la source passe « reporté » 3 h après
LONG_STATUS = {
    "NS": "Not Started",
    "1H": "First Half",
    "HT": "Halftime",
    "2H": "Second Half",
    "ET": "Extra Time",
    "P": "Penalty In Progress",
    "FT": "Match Finished",
    "AET": "Match Finished After Extra Time",
    "PEN": "Match Finished After Penalty",
    "PST": "Match Postponed",
}


@dataclass(frozen=True)
class Competition:
    id: int
    name: str
    country: str | None
    code: str | None
    type: str


# Les 7 compétitions suivies (statpulse_providers.config), recopiées : l'outil ne dépend pas du
# code de production.
COMPETITIONS: tuple[Competition, ...] = (
    Competition(39, "Premier League", "England", "GB-ENG", "League"),
    Competition(140, "La Liga", "Spain", "ES", "League"),
    Competition(135, "Serie A", "Italy", "IT", "League"),
    Competition(78, "Bundesliga", "Germany", "DE", "League"),
    Competition(61, "Ligue 1", "France", "FR", "League"),
    Competition(2, "UEFA Champions League", "World", None, "Cup"),
    Competition(3, "UEFA Europa League", "World", None, "Cup"),
)
BY_ID = {c.id: c for c in COMPETITIONS}


def api_season(day: date) -> int:
    """Saison API-Sports d'une date : bascule au 1er juillet."""
    return day.year if day.month >= 7 else day.year - 1


def parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


@dataclass
class Match:
    id: int
    league: int
    season: int  # saison simulée
    kickoff: datetime  # UTC, décalé
    item: Item  # réponse de la source, décalée, état final
    home: Item
    away: Item

    @property
    def final_status(self) -> str:
        return str(self.item["fixture"]["status"]["short"])


class World:
    def __init__(
        self,
        source: Source,
        *,
        shift_years: int | str = 0,
        now: Callable[[], datetime],
        lineup_lead: timedelta = timedelta(minutes=60),
        injury_lead: timedelta = timedelta(days=3),
        odds_window: tuple[timedelta, timedelta] = (timedelta(days=14), timedelta(days=7)),
    ) -> None:
        self.source = source
        self.now = now
        self.lineup_lead = lineup_lead
        self.injury_lead = injury_lead
        self.odds_window = odds_window
        seasons = [int(i["league"]["season"]) for i in source.fixtures.values()]
        if shift_years == "auto":
            latest = max(seasons) if seasons else api_season(now().date())
            shift_years = max(api_season(now().date()) - latest, 0)
        self.shift_years = int(shift_years)
        self.shift = timedelta(days=364 * self.shift_years)
        self.matches: dict[int, Match] = {}
        self.by_comp_season: dict[tuple[int, int], list[int]] = defaultdict(list)
        self.by_day: dict[date, list[int]] = defaultdict(list)
        self.by_team_season: dict[tuple[int, int], list[int]] = defaultdict(list)
        self.team_country: dict[int, str] = {}
        for item in source.fixtures.values():
            if int(item["league"]["id"]) not in BY_ID:
                continue
            match = self._match(item)
            self.matches[match.id] = match
        for match in sorted(self.matches.values(), key=lambda m: (m.kickoff, m.id)):
            self.by_comp_season[(match.league, match.season)].append(match.id)
            self.by_day[match.kickoff.date()].append(match.id)
            for team in (match.home, match.away):
                self.by_team_season[(int(team["id"]), match.season)].append(match.id)
                country = BY_ID[match.league].country
                if BY_ID[match.league].type == "League" and country:
                    self.team_country.setdefault(int(team["id"]), country)
        for teams in source.teams.values():
            for item in teams.values():
                team = item.get("team") or {}
                if team.get("id") is not None and team.get("country"):
                    self.team_country.setdefault(int(team["id"]), str(team["country"]))
        # absences par match : (équipe, joueur) ; « Questionable » : absent un match sur deux
        self.absent: dict[int, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
        for injuries in source.injuries.values():
            for (fixture_id, player_id), item in injuries.items():
                team_id = (item.get("team") or {}).get("id")
                kind = str((item.get("player") or {}).get("type") or "")
                if team_id is None:
                    continue
                if (
                    kind == "Missing Fixture"
                    or synth.rng("doubt", fixture_id, player_id).random() < 0.5
                ):
                    self.absent[fixture_id][int(team_id)].add(player_id)

    # --- décalage ---------------------------------------------------------------------

    def _shift_iso(self, value: object) -> object:
        if not isinstance(value, str) or not value:
            return value
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return value
        if len(value) == 10:  # une date seule (saisons de /leagues)
            return (parsed + self.shift).date().isoformat()
        return (parsed + self.shift).isoformat()

    def _shift_ts(self, value: object) -> object:
        return value + int(self.shift.total_seconds()) if isinstance(value, int) else value

    def _match(self, item: Item) -> Match:
        item = copy.deepcopy(item)
        fixture, league = item["fixture"], item["league"]
        fixture["date"] = self._shift_iso(fixture["date"])
        fixture["timestamp"] = self._shift_ts(fixture.get("timestamp"))
        periods = fixture.get("periods") or {}
        for key in ("first", "second"):
            periods[key] = self._shift_ts(periods.get(key))
        fixture["periods"] = periods
        league["season"] = int(league["season"]) + self.shift_years
        teams = item["teams"]
        return Match(
            id=int(fixture["id"]),
            league=int(league["id"]),
            season=int(league["season"]),
            kickoff=parse_utc(str(fixture["date"])),
            item=item,
            home=teams["home"],
            away=teams["away"],
        )

    def source_season(self, season: int) -> int:
        return season - self.shift_years

    # --- état d'un match selon l'horloge ----------------------------------------------

    def phase(self, match: Match, now: datetime) -> tuple[str, int | None]:
        """(statut court, minute) à `now`."""
        minutes = (now - match.kickoff).total_seconds() / 60
        final = match.final_status
        if final in UNPLAYED:
            # pas joué dans la source (lue avant le match) : à venir, puis reporté
            return ("NS", None) if minutes < UNPLAYED_AFTER_MINUTES else ("PST", None)
        if final not in FINISHED:  # décision (AWD, WO), report, annulation : tel quel
            return (final, match.item["fixture"]["status"].get("elapsed"))
        if minutes < 0:
            return ("NS", None)
        if minutes < 47:
            return ("1H", min(int(minutes) + 1, 45))
        if minutes < 62:
            return ("HT", 45)
        if minutes < 110:
            return ("2H", min(45 + int(minutes - 62) + 1, 90))
        if final == "FT":
            return ("FT", 90)
        if minutes < 145:
            return ("ET", min(90 + int(minutes - 110) + 1, 120))
        if final == "PEN" and minutes < 160:
            return ("P", 120)
        return (final, 120)

    def render(self, match: Match, now: datetime, *, detail: bool = False) -> Item:
        item = copy.deepcopy(match.item)
        status, elapsed = self.phase(match, now)
        if match.final_status in FINISHED or match.final_status in UNPLAYED:
            item["fixture"]["status"] = {
                "long": LONG_STATUS.get(status, status),
                "short": status,
                "elapsed": elapsed,
                "extra": None,
            }
        score = item.get("score") or {}
        final_goals = item.get("goals") or {}
        if match.final_status not in FINISHED:
            pass  # statut final sans score joué (décision, report) : la réponse de la source
        elif status not in FINISHED:
            ht = score.get("halftime") or {}
            ft = score.get("fulltime") or {}
            partial: dict[str, int | None] = {}
            half: dict[str, int] = {}
            for side in ("home", "away"):
                full = ft.get(side) if ft.get(side) is not None else final_goals.get(side)
                total = int(full) if full is not None else 0
                half[side] = int(ht[side]) if ht.get(side) is not None else total // 2
                if status == "NS":
                    partial[side] = None
                elif status == "1H":
                    partial[side] = half[side] * (elapsed or 0) // 45
                elif status == "HT":
                    partial[side] = half[side]
                elif status == "2H":
                    partial[side] = half[side] + (total - half[side]) * ((elapsed or 45) - 45) // 45
                else:  # prolongation, tirs au but : le score d'après 90 minutes
                    after = final_goals.get(side)
                    partial[side] = int(after) if after is not None else total
                item["teams"][side]["winner"] = None
            half_known = status not in ("NS", "1H")
            empty = {"home": None, "away": None}
            item["goals"] = partial
            item["score"] = {
                "halftime": dict(half) if half_known else dict(empty),
                "fulltime": dict(empty),
                "extratime": dict(empty),
                "penalty": dict(empty),
            }
            if status == "NS":
                item["fixture"]["periods"] = {"first": None, "second": None}
        if detail:
            item.update(self.details(match, now, status))
        return item

    # --- détail (plan Pro : `ids`) ----------------------------------------------------

    def squad(self, team_id: int, season: int) -> list[synth.SquadPlayer]:
        return list(self._squad(team_id, season))

    @cache  # noqa: B019 (monde immuable, vit autant que le serveur)
    def _squad(self, team_id: int, season: int) -> tuple[synth.SquadPlayer, ...]:
        items = self._players_items(team_id, season)
        squad = synth.squad_from_players(team_id, items) if items else []
        if len(squad) < 16:  # effectif inconnu ou trop court : complété par des joueurs inventés
            name = self._team_name(team_id, season)
            known = {p.id for p in squad}
            squad += [p for p in synth.synthetic_squad(team_id, name) if p.id not in known][
                : 23 - len(squad)
            ]
        return tuple(squad)

    def _players_items(self, team_id: int, season: int) -> list[Item]:
        """Statistiques de saison d'une équipe : celles de la saison source, sinon de la saison
        source la plus proche (même effectif, à peu près)."""
        wanted = self.source_season(season)
        seasons = sorted(
            (s for t, s in self.source.players if t == team_id), key=lambda s: (abs(s - wanted), -s)
        )
        if not seasons:
            return []
        return list(self.source.players[(team_id, seasons[0])].values())

    def _team_name(self, team_id: int, season: int) -> str:
        for match_id in self.by_team_season.get((team_id, season), []):
            match = self.matches[match_id]
            for team in (match.home, match.away):
                if int(team["id"]) == team_id:
                    return str(team.get("name") or team_id)
        return f"Team {team_id}"

    def details(self, match: Match, now: datetime, status: str) -> Item:
        source = match.item
        out: Item = {"events": [], "lineups": [], "statistics": [], "players": []}
        if match.final_status not in FINISHED:  # match qui n'a pas été joué
            return out
        lineups_out = now >= match.kickoff - self.lineup_lead or status in FINISHED
        if lineups_out:
            if source.get("lineups"):
                out["lineups"] = copy.deepcopy(source["lineups"])
            else:
                out["lineups"] = [
                    synth.lineup_block(match.id, team, *self._xi(match, team))
                    for team in (match.home, match.away)
                ]
        if status not in FINISHED:
            return out
        if source.get("statistics") and source.get("players"):
            for key in ("events", "statistics", "players"):
                out[key] = copy.deepcopy(source.get(key) or [])
            return out
        goals = self._goals(match)
        sots = {
            side: synth.shots_on_target(match.id, int(team["id"]), goals[side])
            for side, team in (("home", match.home), ("away", match.away))
        }
        events: list[Item] = []
        for side, other, team in (("home", "away", match.home), ("away", "home", match.away)):
            out["statistics"].append(
                synth.team_statistics(match.id, team, goals[side], sots[other], goals[other])
            )
            starters, bench = self._xi(match, team)
            block, team_events = synth.player_statistics(
                match.id, team, starters, bench, goals[side], sots[side]
            )
            out["players"].append(block)
            events.extend(team_events)
        out["events"] = sorted(events, key=lambda e: (e["time"]["elapsed"], e["type"]))
        return out

    def _goals(self, match: Match) -> dict[str, int]:
        """Buts du jeu (prolongation comprise, sans les tirs au but)."""
        goals = match.item.get("goals") or {}
        return {side: int(goals.get(side) or 0) for side in ("home", "away")}

    def _xi(
        self, match: Match, team: Item
    ) -> tuple[list[synth.SquadPlayer], list[synth.SquadPlayer]]:
        team_id = int(team["id"])
        return synth.lineup(
            match.id, team, self.squad(team_id, match.season), self.absent[match.id][team_id]
        )

    # --- points d'accès -----------------------------------------------------------------

    def fixtures_of(self, league: int, season: int) -> list[Item]:
        now = self.now()
        return [
            self.render(self.matches[i], now) for i in self.by_comp_season.get((league, season), [])
        ]

    def fixtures_on(self, day: date) -> list[Item]:
        now = self.now()
        return [self.render(self.matches[i], now) for i in self.by_day.get(day, [])]

    def fixtures_ids(self, ids: Iterable[int]) -> list[Item]:
        now = self.now()
        return [self.render(self.matches[i], now, detail=True) for i in ids if i in self.matches]

    def lineups(self, fixture_id: int) -> list[Item]:
        match = self.matches.get(fixture_id)
        if match is None:
            return []
        now = self.now()
        status, _ = self.phase(match, now)
        return list(self.details(match, now, status)["lineups"])

    def injuries(self, league: int, season: int) -> list[Item]:
        horizon = self.now() + self.injury_lead
        out: list[Item] = []
        for (fixture_id, _), item in sorted(
            self.source.injuries.get((league, self.source_season(season)), {}).items()
        ):
            item = copy.deepcopy(item)
            fixture = item.get("fixture") or {}
            fixture["date"] = self._shift_iso(fixture.get("date"))
            fixture["timestamp"] = self._shift_ts(fixture.get("timestamp"))
            item["league"]["season"] = season
            match = self.matches.get(fixture_id)
            kickoff = (
                match.kickoff
                if match
                else (parse_utc(str(fixture["date"])) if fixture.get("date") else None)
            )
            if kickoff is not None and kickoff <= horizon:
                out.append(item)
        return out

    def teams(self, league: int, season: int) -> list[Item]:
        known = self.source.teams.get((league, self.source_season(season)))
        if known:
            return [copy.deepcopy(item) for _, item in sorted(known.items())]
        seen: dict[int, Item] = {}
        for match_id in self.by_comp_season.get((league, season), []):
            match = self.matches[match_id]
            for team in (match.home, match.away):
                team_id = int(team["id"])
                seen.setdefault(
                    team_id,
                    {
                        "team": {
                            "id": team_id,
                            "name": team.get("name"),
                            "code": None,
                            "country": self.team_country.get(team_id),
                            "founded": None,
                            "national": False,
                            "logo": team.get("logo"),
                        },
                        "venue": {
                            "id": None,
                            "name": None,
                            "address": None,
                            "city": None,
                            "capacity": None,
                            "surface": None,
                            "image": None,
                        },
                    },
                )
        return [seen[k] for k in sorted(seen)]

    def players(self, team_id: int, season: int) -> list[Item]:
        """Statistiques de saison d'une équipe (toutes les pages), triées par joueur."""
        items = [copy.deepcopy(i) for i in self._players_items(team_id, season)]
        league = self._domestic_league(team_id, season)
        if not items:
            team = {"id": team_id, "name": self._team_name(team_id, season), "logo": None}
            items = [
                synth.synthetic_player_item(p, team, league, season)
                for p in self.squad(team_id, season)
            ]
        played = Counter(
            self.matches[i].league for i in self.by_team_season.get((team_id, season), [])
        )
        share = self._season_share(team_id, season)
        for item in items:
            _cover_competitions(item, team_id, played)
            for stat in item.get("statistics") or []:
                stat_league = (stat or {}).get("league") or {}
                stat_league["season"] = season
                if share < 1.0:
                    _scale(stat, share)
        return sorted(items, key=lambda i: int(i["player"]["id"]))

    def _domestic_league(self, team_id: int, season: int) -> Item:
        """Championnat suivi de l'équipe ; sinon la compétition où elle joue (club vu seulement en
        coupe d'Europe) ; sinon la première suivie."""
        comps = [
            BY_ID[self.matches[i].league] for i in self.by_team_season.get((team_id, season), [])
        ]
        comp = next(
            (c for c in comps if c.type == "League"), comps[0] if comps else COMPETITIONS[0]
        )
        return _league(comp)

    def _season_share(self, team_id: int, season: int) -> float:
        ids = self.by_team_season.get((team_id, season), [])
        if not ids:
            return 1.0
        now = self.now()
        played = sum(1 for i in ids if self.matches[i].kickoff + timedelta(hours=2) <= now)
        return played / len(ids)

    def strength(self, team_id: int, season: int) -> float:
        """Buts marqués moins encaissés par match sur la saison source (toutes compétitions)."""
        diff = games = 0
        for match_id in self.by_team_season.get((team_id, season), []):
            match = self.matches[match_id]
            if match.final_status not in FINISHED:
                continue
            goals = self._goals(match)
            home = int(match.home["id"]) == team_id
            diff += (goals["home"] - goals["away"]) * (1 if home else -1)
            games += 1
        return diff / games if games else 0.0

    def odds(self, fixture_id: int, bet: int | None) -> list[Item]:
        match = self.matches.get(fixture_id)
        if match is None or (bet is not None and bet != 1):
            return []
        now = self.now()
        before, after = self.odds_window
        if not match.kickoff - before <= now <= match.kickoff + after:
            return []
        probs = synth.probabilities(
            self.strength(int(match.home["id"]), match.season),
            self.strength(int(match.away["id"]), match.season),
        )
        # dérive par jour avant le coup d'envoi (figée une fois le match commencé)
        days_before = max((match.kickoff - now).days, -1)
        league = match.item["league"]
        update = min(now, match.kickoff).replace(minute=0, second=0, microsecond=0)
        return [
            {
                "league": {
                    k: league.get(k) for k in ("id", "name", "country", "logo", "flag", "season")
                },
                "fixture": {
                    "id": match.id,
                    "timezone": "UTC",
                    "date": match.item["fixture"]["date"],
                    "timestamp": match.item["fixture"].get("timestamp"),
                },
                "update": update.isoformat(),
                "bookmakers": synth.odds_bookmakers(match.id, probs, days_before),
            }
        ]

    def leagues(self, league_id: int | None) -> list[Item]:
        current = api_season(self.now().date())
        out: list[Item] = []
        for comp in COMPETITIONS:
            if league_id is not None and comp.id != league_id:
                continue
            known = sorted(s for (lg, s) in self.by_comp_season if lg == comp.id)
            last = max([current, *known])
            seasons = []
            for year in range(FIRST_SEASON, last + 1):
                ids = self.by_comp_season.get((comp.id, year), [])
                has = bool(ids)
                injuries = bool(self.source.injuries.get((comp.id, self.source_season(year))))
                start = self.matches[ids[0]].kickoff.date().isoformat() if ids else f"{year}-08-01"
                end = (
                    self.matches[ids[-1]].kickoff.date().isoformat() if ids else f"{year + 1}-05-31"
                )
                seasons.append(
                    {
                        "year": year,
                        "start": start,
                        "end": end,
                        "current": year == current,
                        "coverage": {
                            "fixtures": {
                                "events": has,
                                "lineups": has,
                                "statistics_fixtures": has,
                                "statistics_players": has,
                            },
                            "standings": has,
                            "players": has,
                            "top_scorers": has,
                            "top_assists": has,
                            "top_cards": has,
                            "injuries": injuries,
                            "predictions": has,
                            "odds": has,
                        },
                    }
                )
            out.append(
                {
                    "league": {"id": comp.id, "name": comp.name, "type": comp.type, "logo": None},
                    "country": {"name": comp.country, "code": comp.code, "flag": None},
                    "seasons": seasons,
                }
            )
        return out

    def latest_day(self) -> date | None:
        return max(self.by_day) if self.by_day else None


def _league(comp: Competition) -> Item:
    return {"id": comp.id, "name": comp.name, "country": comp.country}


def _cover_competitions(item: Item, team_id: int, played: Counter[int]) -> None:
    """Le vrai `/players?team=&season=` rend une entrée par compétition jouée, coupes d'Europe
    comprises ; la source du plan gratuit n'a souvent que le championnat. Une compétition suivie
    que l'équipe joue dans la saison et qui manque est déduite de l'entrée de l'équipe (son
    championnat de préférence), au prorata des matchs."""
    stats = [s for s in item.get("statistics") or [] if isinstance(s, dict)]
    mine = [s for s in stats if int(((s.get("team") or {}).get("id")) or 0) == team_id]
    if not mine or not played:
        return
    base = next((s for s in mine if int((s.get("league") or {}).get("id") or 0) in played), mine[0])
    base_games = played.get(int((base.get("league") or {}).get("id") or 0)) or max(played.values())
    have = {int((s.get("league") or {}).get("id") or 0) for s in mine}
    for comp_id, games in sorted(played.items()):
        if comp_id in have:
            continue
        extra = copy.deepcopy(base)
        extra["league"] = {
            **_league(BY_ID[comp_id]),
            "season": (base.get("league") or {}).get("season"),
        }
        _scale(extra, min(1.0, games / base_games))
        stats.append(extra)
    item["statistics"] = stats


def _scale(stat: Item, share: float) -> None:
    """Statistiques de saison ramenées à la part des matchs déjà joués (saison en cours)."""
    games, goals = stat.get("games") or {}, stat.get("goals") or {}
    for block, key in (
        (games, "appearences"),
        (games, "lineups"),
        (games, "minutes"),
        (goals, "total"),
        (goals, "assists"),
    ):
        value = block.get(key)
        if isinstance(value, int):
            block[key] = int(value * share)


def now_utc() -> datetime:
    return datetime.now(UTC)
