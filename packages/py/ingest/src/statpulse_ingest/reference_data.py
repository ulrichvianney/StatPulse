"""Référentiel initial des clubs : noms internes et alias openfootball.

Repris de `research/prototype-football/teams.py` (EURO_TO_DOMESTIC) : le code de production
n'importe jamais `research/`. Clé interne = « PAYS:Nom » (convention du prototype).
"""

from statpulse_ingest.names import normalize_name
from statpulse_providers.config import API_SPORTS_COMPETITIONS

COUNTRY_NAMES = {
    "ENG": "England",
    "ESP": "Spain",
    "FRA": "France",
    "GER": "Germany",
    "ITA": "Italy",
}

# Les 55 fédérations de l'UEFA (codes FIFA) : clubs des coupes d'Europe, tours préliminaires
# compris. Les pays du CSV data/seeds/team_aliases_api_sports.csv en font tous partie.
ALL_COUNTRY_NAMES = {
    **COUNTRY_NAMES,
    "ALB": "Albania",
    "AND": "Andorra",
    "ARM": "Armenia",
    "AUT": "Austria",
    "AZE": "Azerbaijan",
    "BEL": "Belgium",
    "BIH": "Bosnia and Herzegovina",
    "BLR": "Belarus",
    "BUL": "Bulgaria",
    "CRO": "Croatia",
    "CYP": "Cyprus",
    "CZE": "Czech Republic",
    "DEN": "Denmark",
    "EST": "Estonia",
    "FIN": "Finland",
    "FRO": "Faroe Islands",
    "GEO": "Georgia",
    "GIB": "Gibraltar",
    "GRE": "Greece",
    "HUN": "Hungary",
    "IRL": "Republic of Ireland",
    "ISL": "Iceland",
    "ISR": "Israel",
    "KAZ": "Kazakhstan",
    "KVX": "Kosovo",
    "LIE": "Liechtenstein",
    "LTU": "Lithuania",
    "LUX": "Luxembourg",
    "LVA": "Latvia",
    "MDA": "Moldova",
    "MKD": "North Macedonia",
    "MLT": "Malta",
    "MNE": "Montenegro",
    "NED": "Netherlands",
    "NIR": "Northern Ireland",
    "NOR": "Norway",
    "POL": "Poland",
    "POR": "Portugal",
    "ROU": "Romania",
    "RUS": "Russia",
    "SCO": "Scotland",
    "SMR": "San Marino",
    "SRB": "Serbia",
    "SUI": "Switzerland",
    "SVK": "Slovakia",
    "SVN": "Slovenia",
    "SWE": "Sweden",
    "TUR": "Turkey",
    "UKR": "Ukraine",
    "WAL": "Wales",
}

# Autres écritures du fournisseur (« Czech-Republic » et « Northern-Ireland » se ramènent déjà
# aux noms ci-dessus une fois normalisés).
_COUNTRY_VARIANTS = {
    "bosnia": "BIH",
    "bosniaherzegovina": "BIH",
    "czechia": "CZE",
    "fyrmacedonia": "MKD",
    "macedonia": "MKD",
    "ireland": "IRL",
    "turkiye": "TUR",
}
_COUNTRY_BY_NAME = {normalize_name(name): code for code, name in ALL_COUNTRY_NAMES.items()}


def country_code(name: str | None) -> str | None:
    """Code FIFA d'un pays de l'UEFA écrit comme le fournisseur (« Czech-Republic »), ou None."""
    if not name:
        return None
    key = normalize_name(name)
    return _COUNTRY_BY_NAME.get(key) or _COUNTRY_VARIANTS.get(key)


# Un club vu dans un championnat prend le pays de ce championnat (convention du prototype :
# Swansea est « ENG:… »), même si une coupe d'Europe est lue ensuite (clé `league` du contexte,
# voir resolver.py). Vu seulement en coupe d'Europe, il prend le pays lu dans `/teams`.
LEAGUE_COUNTRY_CODES: dict[int, str] = {
    c.api_sports_id: code
    for c in API_SPORTS_COMPETITIONS
    if c.kind == "league" and (code := country_code(c.country)) is not None
}


# clé interne -> (nom, code pays, alias openfootball)
TEAM_SEED: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "ENG:Arsenal": ("Arsenal", "ENG", ("Arsenal FC",)),
    "ENG:Aston Villa": ("Aston Villa", "ENG", ("Aston Villa FC",)),
    "ENG:Brighton": ("Brighton", "ENG", ("Brighton & Hove Albion",)),
    "ENG:Chelsea": ("Chelsea", "ENG", ("Chelsea FC",)),
    "ENG:Leicester": ("Leicester", "ENG", ("Leicester City",)),
    "ENG:Liverpool": ("Liverpool", "ENG", ("Liverpool FC",)),
    "ENG:Man City": (
        "Man City",
        "ENG",
        (
            "Manchester City",
            "Manchester City FC",
        ),
    ),
    "ENG:Man United": (
        "Man United",
        "ENG",
        (
            "Manchester United",
            "Manchester United FC",
        ),
    ),
    "ENG:Newcastle": ("Newcastle", "ENG", ("Newcastle United FC",)),
    "ENG:Tottenham": (
        "Tottenham",
        "ENG",
        (
            "Tottenham Hotspur",
            "Tottenham Hotspur FC",
        ),
    ),
    "ENG:West Ham": ("West Ham", "ENG", ("West Ham United",)),
    "ESP:Ath Bilbao": ("Ath Bilbao", "ESP", ("Athletic Club",)),
    "ESP:Ath Madrid": (
        "Ath Madrid",
        "ESP",
        (
            "Atlético Madrid",
            "Club Atlético de Madrid",
        ),
    ),
    "ESP:Barcelona": ("Barcelona", "ESP", ("FC Barcelona",)),
    "ESP:Girona": ("Girona", "ESP", ("Girona FC",)),
    "ESP:Granada": ("Granada", "ESP", ("Granada CF",)),
    "ESP:Betis": ("Betis", "ESP", ("Real Betis",)),
    "ESP:Real Madrid": (
        "Real Madrid",
        "ESP",
        (
            "Real Madrid",
            "Real Madrid CF",
        ),
    ),
    "ESP:Sociedad": (
        "Sociedad",
        "ESP",
        (
            "Real Sociedad",
            "Real Sociedad de Fútbol",
        ),
    ),
    "ESP:Sevilla": ("Sevilla", "ESP", ("Sevilla FC",)),
    "ESP:Valencia": ("Valencia", "ESP", ("Valencia CF",)),
    "ESP:Villarreal": ("Villarreal", "ESP", ("Villarreal CF",)),
    "FRA:Monaco": (
        "Monaco",
        "FRA",
        (
            "AS Monaco",
            "AS Monaco FC",
        ),
    ),
    "FRA:Nantes": ("Nantes", "FRA", ("FC Nantes",)),
    "FRA:Lille": ("Lille", "FRA", ("Lille OSC",)),
    "FRA:Nice": ("Nice", "FRA", ("OGC Nice",)),
    "FRA:Lyon": ("Lyon", "FRA", ("Olympique Lyonnais",)),
    "FRA:Marseille": (
        "Marseille",
        "FRA",
        (
            "Olympique Marseille",
            "Olympique de Marseille",
        ),
    ),
    "FRA:Paris SG": (
        "Paris SG",
        "FRA",
        (
            "Paris Saint-Germain",
            "Paris Saint-Germain FC",
        ),
    ),
    "FRA:Lens": (
        "Lens",
        "FRA",
        (
            "RC Lens",
            "Racing Club de Lens",
        ),
    ),
    "FRA:Brest": ("Brest", "FRA", ("Stade Brestois 29",)),
    "FRA:Rennes": ("Rennes", "FRA", ("Stade Rennais",)),
    "FRA:Toulouse": ("Toulouse", "FRA", ("Toulouse FC",)),
    "GER:Union Berlin": ("Union Berlin", "GER", ("1. FC Union Berlin",)),
    "GER:Hoffenheim": ("Hoffenheim", "GER", ("1899 Hoffenheim",)),
    "GER:Leverkusen": (
        "Leverkusen",
        "GER",
        (
            "Bayer 04 Leverkusen",
            "Bayer Leverkusen",
        ),
    ),
    "GER:Bayern Munich": (
        "Bayern Munich",
        "GER",
        (
            "Bayern München",
            "FC Bayern München",
        ),
    ),
    "GER:M'gladbach": ("M'gladbach", "GER", ("Bor. Mönchengladbach",)),
    "GER:Dortmund": ("Dortmund", "GER", ("Borussia Dortmund",)),
    "GER:Ein Frankfurt": ("Ein Frankfurt", "GER", ("Eintracht Frankfurt",)),
    "GER:RB Leipzig": ("RB Leipzig", "GER", ("RB Leipzig",)),
    "GER:Freiburg": ("Freiburg", "GER", ("SC Freiburg",)),
    "GER:Stuttgart": ("Stuttgart", "GER", ("VfB Stuttgart",)),
    "GER:Wolfsburg": ("Wolfsburg", "GER", ("VfL Wolfsburg",)),
    "ITA:Milan": ("Milan", "ITA", ("AC Milan",)),
    "ITA:Roma": ("Roma", "ITA", ("AS Roma",)),
    "ITA:Atalanta": (
        "Atalanta",
        "ITA",
        (
            "Atalanta",
            "Atalanta BC",
        ),
    ),
    "ITA:Bologna": ("Bologna", "ITA", ("Bologna FC 1909",)),
    "ITA:Inter": (
        "Inter",
        "ITA",
        (
            "FC Internazionale Milano",
            "Inter",
        ),
    ),
    "ITA:Juventus": (
        "Juventus",
        "ITA",
        (
            "Juventus",
            "Juventus FC",
        ),
    ),
    "ITA:Lazio": (
        "Lazio",
        "ITA",
        (
            "Lazio Roma",
            "SS Lazio",
        ),
    ),
    "ITA:Napoli": ("Napoli", "ITA", ("SSC Napoli",)),
}
