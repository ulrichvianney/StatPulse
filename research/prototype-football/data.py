"""Chargement et normalisation des données du prototype.

Sources :
- Championnats nationaux (résultats + cotes) : copie de football-data.co.uk
- Ligue des champions / Ligue Europa (résultats seuls) : openfootball (domaine public)

Sortie : un DataFrame unique de matchs avec des identifiants d'équipe communs.
"""
import re
import glob
import os
import pandas as pd

RAW = os.environ.get("PROTO_RAW", os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw"))

LEAGUES = {
    "premier-league": ("ENG", "Premier League"),
    "la-liga": ("ESP", "Liga"),
    "serie-a": ("ITA", "Serie A"),
    "bundesliga": ("GER", "Bundesliga"),
    "ligue-1": ("FRA", "Ligue 1"),
}
COUNTRY_OF = {v[0]: k for k, v in LEAGUES.items()}

MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def load_domestic():
    frames = []
    for path in sorted(glob.glob(f"{RAW}/domestic/*.csv")):
        name = os.path.basename(path)[:-4]
        league, season = name.rsplit("_", 1)
        df = pd.read_csv(path, encoding="utf-8-sig", on_bad_lines="skip")
        df = df.dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG"])
        out = pd.DataFrame({
            "date": pd.to_datetime(df["Date"], format="mixed", dayfirst=True, errors="coerce"),
            "comp": LEAGUES[league][1],
            "season": "20" + season[:2] + "-" + season[2:],
            "home": df["HomeTeam"].str.strip(),
            "away": df["AwayTeam"].str.strip(),
            "hg": df["FTHG"].astype(int),
            "ag": df["FTAG"].astype(int),
            "neutral": False,
        })
        # Cotes Pinnacle (ouverture = PSH.., clôture = PSCH..) et marché Over/Under 2.5
        for src, dst in [("PSH", "o_h"), ("PSD", "o_d"), ("PSA", "o_a"),
                         ("PSCH", "c_h"), ("PSCD", "c_d"), ("PSCA", "c_a"),
                         ("AvgH", "avg_h"), ("AvgD", "avg_d"), ("AvgA", "avg_a"),
                         ("AvgCH", "avgc_h"), ("AvgCD", "avgc_d"), ("AvgCA", "avgc_a"),
                         ("Avg>2.5", "avg_ov"), ("Avg<2.5", "avg_un"),
                         ("AvgC>2.5", "avgc_ov"), ("AvgC<2.5", "avgc_un"),
                         ("P>2.5", "o_ov"), ("P<2.5", "o_un"),
                         ("PC>2.5", "c_ov"), ("PC<2.5", "c_un"),
                         ("HST", "hst"), ("AST", "ast")]:
            out[dst] = pd.to_numeric(df[src], errors="coerce") if src in df else float("nan")
        out["home"] = LEAGUES[league][0] + ":" + out["home"]
        out["away"] = LEAGUES[league][0] + ":" + out["away"]
        frames.append(out)
    return pd.concat(frames, ignore_index=True)


LINE = re.compile(
    r"^\s*(?:\d{1,2}[:.]\d{2}\s+)?(?P<home>.+?)\s+\((?P<hc>[A-Z]{3})\)\s+v\s+"
    r"(?P<away>.+?)\s+\((?P<ac>[A-Z]{3})\)\s+(?P<rest>.*)$")
DAY = re.compile(r"^\s*\[?(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+(\w{3})\s+(\d{1,2})(?:\s+(\d{4}))?\]?\s*$")


def _score90(rest):
    """Score à 90 minutes, ou None si match annulé / sur tapis vert."""
    if "[" in rest and ("awarded" in rest or "cancelled" in rest or "annulled" in rest):
        return None
    m = re.search(r"a\.e\.t\.\s*\((\d+)-(\d+)", rest)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.match(r"\s*(\d+)-(\d+)", rest)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None


def load_euro():
    rows = []
    for path in sorted(glob.glob(f"{RAW}/euro/*.txt")):
        season, comp = os.path.basename(path)[:-4].split("_")
        comp = {"cl": "Ligue des champions", "el": "Ligue Europa"}[comp]
        date, stage, second_half = None, "", False
        for line in open(path, encoding="utf-8"):
            if line.startswith("▪"):
                stage = line.strip("▪ \n")
                continue
            d = DAY.match(line)
            if d:
                mon, day = MONTHS[d.group(2)], int(d.group(3))
                # année déduite de la saison : juillet-décembre = 1re année, sinon 2e
                # (une fois la phase janvier-juin atteinte, un mois d'été appartient à la
                # 2e année : cas du Final 8 d'août 2020)
                y0 = int(season[:4])
                if mon < 7:
                    second_half = True
                date = pd.Timestamp(y0 + 1 if (mon < 7 or second_half) else y0, mon, day)
                continue
            m = LINE.match(line.rstrip("\n"))
            if not m or date is None:
                continue
            # le score peut être suivi d'un lieu « @ stade »
            rest = m.group("rest").split("@")[0]
            sc = _score90(rest)
            if sc is None:
                continue
            rows.append(dict(date=date, comp=comp, season=season,
                             home_raw=m.group("home").strip(), hc=m.group("hc"),
                             away_raw=m.group("away").strip(), ac=m.group("ac"),
                             hg=sc[0], ag=sc[1], neutral=stage.strip() == "Final"))
    return pd.DataFrame(rows)


def load_all():
    """Tous les matchs, triés par date, avec cotes de marché unifiées.

    Cotes de référence : Pinnacle si disponible, sinon moyenne du marché
    (Pinnacle n'est plus fourni à partir de janvier 2026 dans la source).
    """
    from teams import team_id
    d = load_domestic()
    e = load_euro()
    e["home"] = [team_id(c, n) for c, n in zip(e.hc, e.home_raw)]
    e["away"] = [team_id(c, n) for c, n in zip(e.ac, e.away_raw)]
    e = e.drop(columns=["home_raw", "away_raw", "hc", "ac"])
    df = pd.concat([d, e], ignore_index=True)
    for k in ["h", "d", "a"]:
        df[f"open_{k}"] = df[f"o_{k}"].fillna(df[f"avg_{k}"])
        df[f"close_{k}"] = df[f"c_{k}"].fillna(df[f"avgc_{k}"])
        df[f"pin_close_{k}"] = df[f"c_{k}"]
    for k in ["ov", "un"]:
        df[f"open_{k}"] = df[f"o_{k}"].fillna(df[f"avg_{k}"])
        df[f"close_{k}"] = df[f"c_{k}"].fillna(df[f"avgc_{k}"])
    df["domestic"] = ~df.comp.isin(["Ligue des champions", "Ligue Europa"])
    return df.sort_values(["date", "comp"], kind="stable").reset_index(drop=True)
