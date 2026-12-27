"""Traitement explicite des entités non rapprochées (jamais automatique).

`adopt` et `map` traitent une entité. `adopt-all` adopte d'un coup les clubs dont le pays est
connu, qui ne ressemblent ni à une équipe du même pays ni à un autre club de la liste, et
qu'aucune équipe d'un autre pays ne porte sous le même nom : aperçu d'abord, écriture seulement
sur demande (`--yes`). Le reste demande un choix manuel : rattacher à tort deux clubs, ou en
dédoubler un, fausserait leurs historiques.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.models import Team, TeamAlias, UnmatchedEntity
from statpulse_ingest.names import name_tokens, normalize_name
from statpulse_ingest.reference_data import ALL_COUNTRY_NAMES, country_code
from statpulse_providers.config import API_SPORTS_COMPETITIONS

# Un club vu dans un championnat prend le pays de ce championnat (convention du prototype :
# Swansea est « ENG:… »), même si une coupe d'Europe est lue ensuite (clé `league` du contexte,
# voir resolver.py). Vu seulement en coupe d'Europe, il prend le pays lu dans `/teams`.
LEAGUE_COUNTRY_CODES: dict[int, str] = {
    c.api_sports_id: code
    for c in API_SPORTS_COMPETITIONS
    if c.kind == "league" and (code := country_code(c.country)) is not None
}

# Mots trop courants dans les noms de clubs pour signaler une ressemblance à eux seuls.
GENERIC_TOKENS = frozenset(
    {
        "ac", "afc", "as", "athletic", "atletico", "bk", "ca", "calcio", "cd", "cf", "city",
        "club", "clube", "cs", "de", "del", "fc", "fk", "football", "if", "ik", "la", "le",
        "les", "nk", "of", "olympique", "racing", "rc", "rcd", "real", "royal", "sc", "sd",
        "sk", "sport", "sporting", "ss", "ssc", "stade", "sv", "the", "town", "ud", "union",
        "united",
    }
)  # fmt: skip
SIMILARITY_RATIO = 0.8


class UnmatchedError(Exception):
    pass


async def list_unmatched(session: AsyncSession) -> list[UnmatchedEntity]:
    return list(
        (
            await session.execute(
                select(UnmatchedEntity)
                .where(UnmatchedEntity.resolved.is_(False))
                .order_by(UnmatchedEntity.id)
            )
        ).scalars()
    )


async def _get(session: AsyncSession, entity_id: int) -> UnmatchedEntity:
    entity = await session.get(UnmatchedEntity, entity_id)
    if entity is None or entity.resolved:
        raise UnmatchedError(f"entité {entity_id} introuvable ou déjà traitée")
    if entity.entity_type != "team" or entity.external_id is None:
        raise UnmatchedError("seules les équipes avec un identifiant fournisseur sont gérées")
    return entity


def team_country_code(entity: UnmatchedEntity) -> str | None:
    """Code pays du club : celui du championnat où il a été vu, sinon celui lu dans `/teams`."""
    ctx = entity.context or {}
    for competition in (ctx.get("league"), ctx.get("competition")):
        if competition in LEAGUE_COUNTRY_CODES:
            return LEAGUE_COUNTRY_CODES[competition]
    return country_code(ctx.get("country"))


def _default_key(entity: UnmatchedEntity) -> str:
    """« PAYS:Nom » (convention du prototype)."""
    code = team_country_code(entity)
    if code is None or not entity.name:
        raise UnmatchedError(
            "pays introuvable (coupe d'Europe ?) : donner la clé interne avec --key PAYS:Nom"
        )
    return f"{code}:{entity.name}"


def _significant(name: str) -> set[str]:
    return {t for t in name_tokens(name) if len(t) >= 3 and not t.isdigit()} - GENERIC_TOKENS


def _prefix_match(a: str, b: str) -> bool:
    """« man » et « manchester », « wolves » et « wolverhampton » : même début de mot."""
    common = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        common += 1
    return common >= min(4, len(a), len(b))


def similar_names(a: str, b: str) -> bool:
    """Deux noms qui pourraient désigner le même club (dans le doute : oui)."""
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return False
    if na == nb or (min(len(na), len(nb)) >= 4 and (na in nb or nb in na)):
        return True
    if SequenceMatcher(None, na, nb).ratio() >= SIMILARITY_RATIO:
        return True
    return any(_prefix_match(x, y) for x in _significant(a) for y in _significant(b))


@dataclass
class Adoption:
    """Ce que `adopt-all` ferait d'une entité : la créer (`key`), ou la laisser de côté."""

    entity: UnmatchedEntity
    key: str | None
    reason: str | None = None
    similar: list[str] = field(default_factory=list)  # équipes en cause (ressemblance, lien…)


async def _known_names(session: AsyncSession) -> list[tuple[str, set[str]]]:
    """(clé, noms connus) de chaque équipe : nom, nom de la clé, alias."""
    names: dict[int, set[str]] = defaultdict(set)
    keys: dict[int, str] = {}
    for team_id, key, name in (
        await session.execute(select(Team.id, Team.internal_key, Team.name))
    ).all():
        keys[team_id] = key
        names[team_id] |= {name, key.split(":", 1)[-1]}
    for team_id, alias in (
        await session.execute(
            select(TeamAlias.team_id, TeamAlias.name).where(TeamAlias.name.is_not(None))
        )
    ).all():
        if alias:
            names[team_id].add(alias)
    return [(key, names[team_id]) for team_id, key in keys.items()]


async def _linked_ids(session: AsyncSession) -> dict[tuple[str, str], str]:
    """(fournisseur, identifiant) -> clé de l'équipe à laquelle il est déjà rattaché."""
    rows = await session.execute(
        select(TeamAlias.provider, TeamAlias.external_id, Team.internal_key)
        .join(Team, Team.id == TeamAlias.team_id)
        .where(TeamAlias.external_id.is_not(None))
    )
    return {(provider, ext): key for provider, ext, key in rows.all() if ext is not None}


async def plan_adoptions(session: AsyncSession) -> list[Adoption]:
    """Pour chaque équipe non rapprochée : clé à créer, ou raison de la laisser au choix manuel.

    Comparée aux équipes du même pays, aux homonymes des autres pays et aux autres clubs de la
    liste : deux clubs qui se ressemblent ne sont jamais créés d'office.
    """
    known = await _known_names(session)
    linked = await _linked_ids(session)
    taken = {key for key, _ in known}
    by_country: dict[str, list[tuple[str, set[str]]]] = defaultdict(list)
    by_name: dict[str, set[str]] = defaultdict(set)  # nom normalisé -> clés, tous pays
    for key, names in known:
        by_country[key.split(":", 1)[0]].append((key, names))
        for known_name in names:
            if normalized := normalize_name(known_name):
                by_name[normalized].add(key)
    plans: list[Adoption] = []
    planned: dict[str, list[tuple[str, str]]] = defaultdict(list)  # pays -> (clé, nom) prévus
    for entity in await list_unmatched(session):
        if entity.entity_type != "team" or entity.external_id is None:
            continue
        name, code = entity.name or "", team_country_code(entity)
        if (team := linked.get((entity.provider, entity.external_id))) is not None:
            # relié depuis (par son nom, pendant une lecture) : à confirmer avec `map`
            plans.append(Adoption(entity, None, "identifiant déjà rattaché", [team]))
            continue
        if not normalize_name(name):  # aucune lettre latine ni chiffre : rien à comparer
            plans.append(Adoption(entity, None, "nom impossible à comparer"))
            continue
        if code is None:
            plans.append(Adoption(entity, None, "pays inconnu"))
            continue
        key = f"{code}:{name}"
        similar = sorted(
            k for k, names in by_country[code] if any(similar_names(name, n) for n in names)
        )
        homonyms = sorted(by_name.get(normalize_name(name), set()))
        twins = sorted(k for k, n in planned[code] if similar_names(name, n))
        if key in taken:
            plans.append(Adoption(entity, None, "clé déjà prise", sorted({key, *similar})))
        elif similar:
            plans.append(Adoption(entity, None, "ressemble à une équipe connue", similar))
        elif homonyms:
            plans.append(Adoption(entity, None, "même nom qu'une équipe d'un autre pays", homonyms))
        elif (entity.context or {}).get("reason") == "ambigu":
            plans.append(Adoption(entity, None, "nom porté par plusieurs équipes connues"))
        elif twins:
            plans.append(Adoption(entity, None, "ressemble à un autre club de la liste", twins))
        else:
            planned[code].append((key, name))
            plans.append(Adoption(entity, key))
    return plans


async def adopt_all(session: AsyncSession, plans: list[Adoption]) -> list[Team]:
    """Crée les équipes que propose `plans` (calculé par `plan_adoptions` dans la même
    transaction) ; le reste ne change pas. Une erreur annule tout avec la transaction."""
    return [await adopt_team(session, p.entity.id, p.key) for p in plans if p.key is not None]


async def adopt_team(session: AsyncSession, entity_id: int, key: str | None = None) -> Team:
    """Crée explicitement une nouvelle équipe interne pour une entité non rapprochée."""
    entity = await _get(session, entity_id)
    if (linked := await _linked_key(session, entity)) is not None:
        raise UnmatchedError(
            f"l'identifiant {entity.external_id} est déjà rattaché à {linked} : "
            f"`map {entity.id} \"{linked}\"` s'il s'agit du même club"
        )
    internal_key = key or _default_key(entity)
    if await session.scalar(select(Team.id).where(Team.internal_key == internal_key)):
        raise UnmatchedError(f"la clé {internal_key} existe déjà : utiliser `map` pour la lier")
    country = ALL_COUNTRY_NAMES.get(internal_key.split(":", 1)[0])
    team = Team(internal_key=internal_key, name=entity.name or internal_key, country=country)
    session.add(team)
    await session.flush()
    await _link(session, entity, team)
    return team


async def map_team(session: AsyncSession, entity_id: int, team_key: str) -> Team:
    """Rattache l'entité à une équipe interne existante."""
    entity = await _get(session, entity_id)
    team = (
        await session.execute(select(Team).where(Team.internal_key == team_key))
    ).scalar_one_or_none()
    if team is None:
        raise UnmatchedError(f"équipe {team_key} introuvable")
    await _link(session, entity, team)
    return team


async def _linked_key(session: AsyncSession, entity: UnmatchedEntity) -> str | None:
    """Clé de l'équipe à laquelle l'identifiant fournisseur de l'entité est déjà rattaché."""
    return await session.scalar(
        select(Team.internal_key)
        .join(TeamAlias, TeamAlias.team_id == Team.id)
        .where(TeamAlias.provider == entity.provider, TeamAlias.external_id == entity.external_id)
    )


async def _link(session: AsyncSession, entity: UnmatchedEntity, team: Team) -> None:
    """Rattache l'identifiant à `team` ; refuse s'il l'est déjà à une autre équipe."""
    await session.execute(
        insert(TeamAlias)
        .values(team_id=team.id, provider=entity.provider, external_id=entity.external_id)
        .on_conflict_do_nothing()
    )
    linked = await _linked_key(session, entity)
    if linked != team.internal_key:
        raise UnmatchedError(f"l'identifiant {entity.external_id} est déjà rattaché à {linked}")
    entity.resolved = True
