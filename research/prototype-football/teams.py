"""Référentiel maître (version prototype) : noms openfootball -> noms football-data.

Les clubs hors des 5 grands championnats reçoivent un identifiant « PAYS:Nom ».
"""
EURO_TO_DOMESTIC = {
    "Arsenal FC": "Arsenal", "Aston Villa FC": "Aston Villa", "Brighton & Hove Albion": "Brighton",
    "Chelsea FC": "Chelsea", "Leicester City": "Leicester", "Liverpool FC": "Liverpool",
    "Manchester City": "Man City", "Manchester City FC": "Man City",
    "Manchester United": "Man United", "Manchester United FC": "Man United",
    "Newcastle United FC": "Newcastle", "Tottenham Hotspur": "Tottenham",
    "Tottenham Hotspur FC": "Tottenham", "West Ham United": "West Ham",
    "Athletic Club": "Ath Bilbao", "Atlético Madrid": "Ath Madrid", "Club Atlético de Madrid": "Ath Madrid",
    "FC Barcelona": "Barcelona", "Girona FC": "Girona", "Granada CF": "Granada", "Real Betis": "Betis",
    "Real Madrid": "Real Madrid", "Real Madrid CF": "Real Madrid", "Real Sociedad": "Sociedad",
    "Real Sociedad de Fútbol": "Sociedad", "Sevilla FC": "Sevilla", "Valencia CF": "Valencia",
    "Villarreal CF": "Villarreal",
    "AS Monaco": "Monaco", "AS Monaco FC": "Monaco", "FC Nantes": "Nantes", "Lille OSC": "Lille",
    "OGC Nice": "Nice", "Olympique Lyonnais": "Lyon", "Olympique Marseille": "Marseille",
    "Olympique de Marseille": "Marseille", "Paris Saint-Germain": "Paris SG",
    "Paris Saint-Germain FC": "Paris SG", "RC Lens": "Lens", "Racing Club de Lens": "Lens",
    "Stade Brestois 29": "Brest", "Stade Rennais": "Rennes", "Toulouse FC": "Toulouse",
    "1. FC Union Berlin": "Union Berlin", "1899 Hoffenheim": "Hoffenheim",
    "Bayer 04 Leverkusen": "Leverkusen", "Bayer Leverkusen": "Leverkusen",
    "Bayern München": "Bayern Munich", "FC Bayern München": "Bayern Munich",
    "Bor. Mönchengladbach": "M'gladbach", "Borussia Dortmund": "Dortmund",
    "Eintracht Frankfurt": "Ein Frankfurt", "RB Leipzig": "RB Leipzig", "SC Freiburg": "Freiburg",
    "VfB Stuttgart": "Stuttgart", "VfL Wolfsburg": "Wolfsburg",
    "AC Milan": "Milan", "AS Roma": "Roma", "Atalanta": "Atalanta", "Atalanta BC": "Atalanta",
    "Bologna FC 1909": "Bologna", "FC Internazionale Milano": "Inter", "Inter": "Inter",
    "Juventus": "Juventus", "Juventus FC": "Juventus", "Lazio Roma": "Lazio", "SS Lazio": "Lazio",
    "SSC Napoli": "Napoli",
}
BIG5 = {"ENG", "ESP", "ITA", "GER", "FRA"}


def team_id(country, raw):
    if country in BIG5:
        if raw not in EURO_TO_DOMESTIC:
            raise KeyError(f"Club non référencé : {country} {raw}")
        return f"{country}:{EURO_TO_DOMESTIC[raw]}"
    return f"{country}:{raw}"
