"""Rapprochement groupé des équipes inconnues : pays, ressemblances, aperçu puis écriture."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core.models import Team, TeamAlias, UnmatchedEntity
from statpulse_ingest.normalize import ingest_teams
from statpulse_ingest.reference_data import ALL_COUNTRY_NAMES, country_code
from statpulse_ingest.resolver import TeamResolver, record_unmatched
from statpulse_ingest.unmatched import (
    adopt_all,
    list_unmatched,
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
        context={**context, "reason": "inconnu"},
    )


def test_country_comes_from_the_league_then_from_the_teams_payload() -> None:
    assert team_country_code(_entity("1", "Swansea", competition=39, country="Wales")) == "ENG"
    assert team_country_code(_entity("2", "Dundalk", competition=3, country="Ireland")) == "IRL"
    assert team_country_code(_entity("3", "Inconnu", competition=2)) is None


async def _setup(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine)() as s, s.begin():
        s.add(Team(internal_key="POR:Sporting CP", name="Sporting CP", country="Portugal"))
        s.add(Team(internal_key="ENG:Man United", name="Man United", country="England"))
        s.add_all(
            [
                _entity("101", "Vitória Guimarães", competition=3, country="Portugal"),
                _entity("102", "Manchester United", competition=39),
                _entity("103", "FC Santa Coloma", competition=2, country="Andorra"),
                _entity("104", "Club Sans Pays", competition=2),
                _entity("105", "Sporting CP", competition=2, country="Portugal"),
                _entity("106", "Vitoria SC Guimaraes", competition=3, country="Portugal"),
            ]
        )


async def _count(engine: AsyncEngine, model: Any) -> int:
    async with async_sessionmaker(engine)() as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


async def test_plan_then_adopt_only_what_is_safe(teams: AsyncEngine) -> None:
    await _setup(teams)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s:
        plans = {p.entity.external_id: p for p in await plan_adoptions(s)}
    assert plans["101"].key == "POR:Vitória Guimarães"
    assert plans["103"].key == "AND:FC Santa Coloma"
    assert (plans["102"].key, plans["102"].similar) == (None, ["ENG:Man United"])
    assert plans["104"].reason == "pays inconnu"
    assert plans["105"].reason == "clé déjà prise"
    # deux écritures du même club dans la liste : seule la première est proposée
    assert plans["106"].key is None and plans["106"].similar == ["POR:Vitória Guimarães"]

    before = await _count(teams, Team)  # l'aperçu n'écrit rien
    assert before == 5

    async with sessions() as s, s.begin():
        created = await adopt_all(s)
    assert sorted(t.internal_key for t in created) == [
        "AND:FC Santa Coloma",
        "POR:Vitória Guimarães",
    ]
    assert {t.country for t in created} == {"Andorra", "Portugal"}
    assert await _count(teams, Team) == before + 2
    async with sessions() as s:
        left = sorted(str(e.external_id) for e in await list_unmatched(s))
        aliases = set((await s.execute(select(TeamAlias.external_id))).scalars())
    assert left == ["102", "104", "105", "106"]
    assert {"101", "103"} <= aliases

    async with sessions() as s, s.begin():  # relancer ne crée rien de plus
        assert await adopt_all(s) == []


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
