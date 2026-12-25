"""Référentiel initial des clubs : noms internes et alias openfootball.

Repris de `research/prototype-football/teams.py` (EURO_TO_DOMESTIC) : le code de production
n'importe jamais `research/`. Clé interne = « PAYS:Nom » (convention du prototype).
"""

COUNTRY_NAMES = {
    "ENG": "England",
    "ESP": "Spain",
    "FRA": "France",
    "GER": "Germany",
    "ITA": "Italy",
}

# Tous les pays du CSV data/seeds/team_aliases_api_sports.csv (clubs des coupes d'Europe).
ALL_COUNTRY_NAMES = {
    **COUNTRY_NAMES,
    "AUT": "Austria",
    "AZE": "Azerbaijan",
    "BEL": "Belgium",
    "BUL": "Bulgaria",
    "CRO": "Croatia",
    "CYP": "Cyprus",
    "CZE": "Czech Republic",
    "DEN": "Denmark",
    "GRE": "Greece",
    "HUN": "Hungary",
    "ISR": "Israel",
    "LVA": "Latvia",
    "MDA": "Moldova",
    "NED": "Netherlands",
    "NOR": "Norway",
    "POL": "Poland",
    "POR": "Portugal",
    "ROU": "Romania",
    "SCO": "Scotland",
    "SRB": "Serbia",
    "SUI": "Switzerland",
    "SVK": "Slovakia",
    "SWE": "Sweden",
    "TUR": "Turkey",
    "UKR": "Ukraine",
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
