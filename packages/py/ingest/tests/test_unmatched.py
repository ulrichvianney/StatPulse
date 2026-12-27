"""Rapprochement groupé des équipes inconnues : pays, ressemblances, aperçu puis écriture."""

import asyncio
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from typer.testing import CliRunner

from statpulse_core.models import Team, TeamAlias, UnmatchedEntity
from statpulse_core.settings import Settings
from statpulse_ingest import cli
from statpulse_ingest.normalize import ingest_teams
from statpulse_ingest.reference_data import ALL_COUNTRY_NAMES, country_code
from statpulse_ingest.resolver import TeamResolver, record_unmatched
from statpulse_ingest.unmatched import (
    UnmatchedError,
    adopt_all,
    adopt_team,
    list_unmatched,
    map_team,
    plan_adoptions,
    similar_names,
    team_country_code,
)


def test_country_codes_cover_uefa_and_provider_spellings() -> None:
    assert len(ALL_COUNTRY_NAMES) == 55  # les 55 fédérations de l'UEFA
    assert country_code("Czech-Republic") == "CZE"
    assert country_code("Northern-Ireland") == "NIR"
    assert country_code("Faroe-Islands") == "FRO"
    assert country_code("Bosnia") == "BIH"
    assert country_code("Ireland") == "IRL"
    assert country_code("England") == "ENG"
    assert country_code("Atlantide") is None
    assert country_code(None) is None


def test_similar_names_err_on_the_side_of_caution() -> None:
    assert similar_names("Manchester United", "Man United")  # abréviation
    assert similar_names("Wolverhampton Wanderers", "Wolves")
    assert similar_names("West Bromwich Albion", "West Brom")
    assert similar_names("Bayern München", "Bayern Munich")
    assert similar_names("Vitória Guimarães", "Vitoria SC Guimaraes")
    assert not similar_names("Sporting Braga", "Sporting CP")  # mots courants seulement
    assert not similar_names("Real Madrid", "Real Sociedad")
    assert not similar_names("Hull City", "Leicester City")


def _entity(ext: str, name: str, **context: Any) -> UnmatchedEntity:
    return UnmatchedEntity(
        provider="api_sports",
        entity_type="team",
        key=ext,
        external_id=ext,
        name=name,
        context={"reason": "inconnu", **context},
    )


def test_country_comes_from_the_league_then_from_the_teams_payload() -> None:
    assert team_country_code(_entity("1", "Swansea", competition=39, country="Wales")) == "ENG"
    assert team_country_code(_entity("2", "Dundalk", competition=3, country="Ireland")) == "IRL"
    assert team_country_code(_entity("3", "Inconnu", competition=2)) is None
    # vu en championnat, puis en coupe d'Europe : le championnat l'emporte
    swansea = _entity("4", "Swansea", league=39, competition=2, country="Wales")
    assert team_country_code(swansea) == "ENG"


async def _setup(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine)() as s, s.begin():
        sporting = Team(internal_key="POR:Sporting CP", name="Sporting CP", country="Portugal")
        s.add(sporting)
        s.add(Team(internal_key="ENG:Man United", name="Man United", country="England"))
        await s.flush()
        # identifiant relié depuis son entrée dans la file (par son nom, pendant une lecture)
        s.add(TeamAlias(team_id=sporting.id, provider="api_sports", external_id="108"))
        s.add_all(
            [
                _entity("101", "Vitória Guimarães", competition=3, country="Portugal"),
                _entity("102", "Manchester United", competition=39),
                _entity("103", "FC Santa Coloma", competition=2, country="Andorra"),
                _entity("104", "Club Sans Pays", competition=2),
                _entity("105", "Sporting CP", competition=2, country="Portugal"),
                _entity("106", "Vitoria SC Guimaraes", competition=3, country="Portugal"),
                _entity("107", "Динамо", competition=2, country="Belarus"),
                _entity("108", "Lokomotiv Plovdiv", competition=3, country="Bulgaria"),
                _entity("109", "Man United", competition=2, country="Wales"),
                _entity("110", "Ajax", competition=2, country="Netherlands", reason="ambigu"),
            ]
        )


async def _count(engine: AsyncEngine, model: Any) -> int:
    async with async_sessionmaker(engine)() as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


async def _left(engine: AsyncEngine) -> list[str]:
    async with async_sessionmaker(engine)() as s:
        return sorted(str(e.external_id) for e in await list_unmatched(s))


async def test_plan_then_adopt_only_what_is_safe(teams: AsyncEngine) -> None:
    await _setup(teams)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s:
        plans = {p.entity.external_id: p for p in await plan_adoptions(s)}
    assert plans["101"].key == "POR:Vitória Guimarães"
    assert plans["103"].key == "AND:FC Santa Coloma"
    manual = {ext: (p.reason, p.similar) for ext, p in plans.items() if p.key is None}
    assert manual == {
        "102": ("ressemble à une équipe connue", ["ENG:Man United"]),
        "104": ("pays inconnu", []),
        "105": ("clé déjà prise", ["POR:Sporting CP"]),
        # deux écritures du même club dans la liste : seule la première est proposée
        "106": ("ressemble à un autre club de la liste", ["POR:Vitória Guimarães"]),
        "107": ("nom impossible à comparer", []),
        "108": ("identifiant déjà rattaché", ["POR:Sporting CP"]),
        "109": ("même nom qu'un club d'un autre pays", ["ENG:Man United"]),
        "110": ("nom porté par plusieurs équipes connues", []),
    }

    before = await _count(teams, Team)
    assert before == 5
    async with sessions() as s, s.begin():
        created = await adopt_all(s, await plan_adoptions(s))
    assert sorted(t.internal_key for t in created) == [
        "AND:FC Santa Coloma",
        "POR:Vitória Guimarães",
    ]
    assert {t.country for t in created} == {"Andorra", "Portugal"}
    assert await _count(teams, Team) == before + 2
    async with sessions() as s:
        aliases = set((await s.execute(select(TeamAlias.external_id))).scalars())
    assert await _left(teams) == ["102", "104", "105", "106", "107", "108", "109", "110"]
    assert {"101", "103"} <= aliases

    async with sessions() as s, s.begin():  # relancer ne crée rien de plus
        assert await adopt_all(s, await plan_adoptions(s)) == []


async def test_an_identifier_already_linked_never_gets_a_second_team(teams: AsyncEngine) -> None:
    await _setup(teams)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s:
        entity_id = await s.scalar(
            select(UnmatchedEntity.id).where(UnmatchedEntity.external_id == "108")
        )
    assert entity_id is not None
    with pytest.raises(UnmatchedError, match="déjà rattaché à POR:Sporting CP"):
        async with sessions() as s, s.begin():
            await adopt_team(s, entity_id, "BUL:Lokomotiv Plovdiv")
    with pytest.raises(UnmatchedError, match="déjà rattaché à POR:Sporting CP"):
        async with sessions() as s, s.begin():
            await map_team(s, entity_id, "ENG:Man United")
    assert await _count(teams, Team) == 5  # aucune équipe orpheline
    async with sessions() as s, s.begin():  # confirmé vers la même équipe : retiré de la file
        await map_team(s, entity_id, "POR:Sporting CP")
    assert "108" not in await _left(teams)
    assert await _count(teams, TeamAlias) == 1


async def test_adopt_all_previews_then_writes_only_with_yes(
    teams: AsyncEngine, migrated: tuple[AsyncEngine, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _setup(teams)
    _, schema = migrated
    # la commande ouvre sa propre connexion (sa propre boucle) sur le schéma de test
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, database_url="postgresql://remplacee/par-create-engine"
    )
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(
        cli,
        "create_engine",
        lambda **_: create_async_engine(
            teams.url, connect_args={"server_settings": {"search_path": schema}}
        ),
    )

    async def state() -> tuple[int, int, int]:
        return await _count(teams, Team), await _count(teams, TeamAlias), len(await _left(teams))

    async def invoke(*args: str) -> Any:
        return await asyncio.to_thread(CliRunner().invoke, cli.app, ["unmatched", *args])

    before = await state()
    preview = await invoke("adopt-all")
    assert preview.exit_code == 0, preview.output
    assert "Équipes à créer : 2" in preview.output
    assert "À traiter à la main (map ou adopt --key) : 8" in preview.output
    assert "Aperçu seulement : rien n'est écrit" in preview.output
    assert await state() == before  # l'aperçu n'écrit rien

    done = await invoke("adopt-all", "--yes")
    assert done.exit_code == 0, done.output
    assert "Équipes créées : 2" in done.output
    assert "  AND:FC Santa Coloma\n" in done.output
    assert "  POR:Vitória Guimarães\n" in done.output
    assert await state() == (before[0] + 2, before[1] + 2, before[2] - 2)


@pytest.mark.parametrize(
    "error",
    [
        UnmatchedError("entité 7 introuvable ou déjà traitée"),
        IntegrityError("INSERT INTO teams", {}, Exception("doublon")),
    ],
)
def test_adopt_all_reports_errors_without_traceback(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def failing(*_: Any, **__: Any) -> Any:
        raise error

    monkeypatch.setattr(cli, "_run", failing)
    result = CliRunner().invoke(cli.app, ["unmatched", "adopt-all", "--yes"])
    assert result.exit_code == 1
    assert "Rien n'est écrit" in result.output and "Traceback" not in result.output


async def test_teams_payload_country_survives_later_fixture_contexts(teams: AsyncEngine) -> None:
    body = {"response": [{"team": {"id": 700, "name": "Ferencváros", "country": "Hungary"}}]}
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s, s.begin():
        resolver = await TeamResolver.load(s, "api_sports")
        counts = await ingest_teams(s, body, resolver, competition=2)
        # puis le même club vu dans un match : le contexte est complété, pas remplacé
        await record_unmatched(
            s,
            provider="api_sports",
            entity_type="team",
            external_id="700",
            name="Ferencváros",
            context={"competition": 2, "fixture": 42, "reason": "inconnu"},
        )
    assert counts["teams_unmatched"] == 1
    async with sessions() as s:
        (entity,) = await list_unmatched(s)
    assert entity.context == {
        "competition": 2,
        "country": "Hungary",
        "fixture": 42,
        "reason": "inconnu",
    }
    assert entity.occurrences == 2 and team_country_code(entity) == "HUN"


async def test_a_league_read_keeps_the_club_country_after_a_cup_read(teams: AsyncEngine) -> None:
    body = {"response": [{"team": {"id": 800, "name": "Swansea", "country": "Wales"}}]}
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s, s.begin():
        resolver = await TeamResolver.load(s, "api_sports")
        await ingest_teams(s, body, resolver, competition=39)  # Premier League
        await resolver.resolve(s, 800, "Swansea", context={"competition": 2, "fixture": 9})
    async with sessions() as s:
        (entity,) = await list_unmatched(s)
    assert entity.context is not None
    assert (entity.context["league"], entity.context["competition"]) == (39, 2)
    assert team_country_code(entity) == "ENG"


async def test_two_new_clubs_of_the_same_name_in_two_countries_wait_for_a_choice(
    teams: AsyncEngine,
) -> None:
    async with async_sessionmaker(teams)() as s, s.begin():
        s.add(_entity("201", "Dinamo", competition=2, country="Georgia"))
        s.add(_entity("202", "Dinamo", competition=3, country="Belarus"))
    async with async_sessionmaker(teams)() as s:
        plans = {p.entity.external_id: p for p in await plan_adoptions(s)}
    assert plans["201"].key == "GEO:Dinamo"
    assert (plans["202"].key, plans["202"].reason, plans["202"].similar) == (
        None,
        "même nom qu'un club d'un autre pays",
        ["GEO:Dinamo"],
    )


async def test_a_queued_identifier_is_never_linked_by_name_afterwards(teams: AsyncEngine) -> None:
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s, s.begin():
        resolver = await TeamResolver.load(s, "api_sports")
        assert await resolver.resolve(s, 950, "Omega Rovers", context={"competition": 39}) is None
    async with sessions() as s, s.begin():  # puis une équipe du même nom apparaît (homonyme ?)
        s.add(Team(internal_key="WAL:Omega Rovers", name="Omega Rovers", country="Wales"))
    async with sessions() as s, s.begin():
        resolver = await TeamResolver.load(s, "api_sports")
        # en attente : aucun match écrit sous cette équipe tant que `map` n'a pas tranché
        assert await resolver.resolve(s, 950, "Omega Rovers", context={"competition": 39}) is None
        # identifiant jamais vu : rattaché par son nom, comme avant
        assert await resolver.resolve(s, 951, "Omega Rovers", context={"competition": 39})
    async with sessions() as s:
        aliases = set((await s.execute(select(TeamAlias.external_id))).scalars())
        (entity,) = await list_unmatched(s)
        (plan,) = await plan_adoptions(s)
    assert aliases == {"951"}
    assert entity.external_id == "950" and entity.context is not None
    assert entity.context["reason"] == "à confirmer" and entity.occurrences == 2
    assert (plan.reason, plan.similar) == (
        "même nom qu'un club d'un autre pays",
        ["WAL:Omega Rovers"],
    )


async def test_names_without_latin_letters_never_link_by_name(teams: AsyncEngine) -> None:
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s, s.begin():
        s.add(Team(internal_key="BLR:Динамо", name="Динамо", country="Belarus"))
    async with sessions() as s, s.begin():
        resolver = await TeamResolver.load(s, "api_sports")
        # les deux noms se normalisent en "" : sans garde, ils seraient « le même club »
        assert await resolver.resolve(s, 900, "Спартак", context={"competition": 2}) is None
    assert await _left(teams) == ["900"]
    assert await _count(teams, TeamAlias) == 0
