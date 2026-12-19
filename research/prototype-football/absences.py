"""Rapprochement des données API-Sports (matchs + blessures/suspensions) avec nos matchs.

Étapes :
1. Chaque match API-Sports est associé à un de nos matchs : même compétition,
   même score, date à ±1 jour, puis vote majoritaire pour fixer la correspondance
   des noms d'équipes ; on ne garde que les matchs dont les deux équipes concordent.
2. Pour chaque équipe et chaque match : nombre de joueurs « Missing Fixture »
   (absents confirmés) et « Questionable » (incertains).
"""
import glob
import json
import os
from collections import Counter, defaultdict
import pandas as pd

API = os.environ.get("PROTO_API", os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw", "apisports", "api_cache"))
COMP = {39: "Premier League", 140: "Liga", 135: "Serie A", 78: "Bundesliga", 61: "Ligue 1",
        2: "Ligue des champions", 3: "Ligue Europa"}


def _load(pattern):
    for f in sorted(glob.glob(os.path.join(API, pattern))):
        b = json.load(open(f, encoding="utf-8"))
        if b.get("errors"):
            continue
        yield b


def api_fixtures():
    rows = []
    for b in _load("fixtures__league-*_season-*.json"):
        for x in b["response"]:
            if x["fixture"]["status"]["short"] not in ("FT", "AET", "PEN"):
                continue
            g = x.get("score", {}).get("fulltime") or x["goals"]
            rows.append(dict(fid=x["fixture"]["id"], comp=COMP[x["league"]["id"]],
                             date=pd.Timestamp(x["fixture"]["date"][:10]),
                             home_api=x["teams"]["home"]["name"], away_api=x["teams"]["away"]["name"],
                             home_api_id=x["teams"]["home"]["id"], away_api_id=x["teams"]["away"]["id"],
                             hg=g["home"], ag=g["away"]))
    return pd.DataFrame(rows).drop_duplicates("fid")


def api_injuries():
    rows = []
    for b in _load("injuries__league-*_season-*.json"):
        for x in b["response"]:
            rows.append(dict(fid=x["fixture"]["id"], team_api_id=x["team"]["id"],
                             player_id=x["player"]["id"], type=x["player"]["type"],
                             reason=x["player"]["reason"]))
    return pd.DataFrame(rows).drop_duplicates(["fid", "team_api_id", "player_id"])


def link(matches):
    """Renvoie (table fid -> index de notre match, correspondance équipes API -> nos ids)."""
    fx = api_fixtures()
    ours = matches[matches.date >= fx.date.min() - pd.Timedelta(days=2)].copy()
    ours["key"] = list(zip(ours.comp, ours.hg, ours.ag))
    by_key = defaultdict(list)
    for i, r in ours.iterrows():
        by_key[r.key].append((r.date, i))
    votes = defaultdict(Counter)
    cand = {}
    for r in fx.itertuples():
        # le score API « fulltime » inclut la prolongation ; nos scores sont à 90 min
        options = [i for d, i in by_key.get((r.comp, r.hg, r.ag), []) if abs((d - r.date).days) <= 1]
        cand[r.fid] = options
        if len(options) == 1:
            m = ours.loc[options[0]]
            votes[r.home_api_id][m.home] += 1
            votes[r.away_api_id][m.away] += 1
    team_map = {t: v.most_common(1)[0][0] for t, v in votes.items()}
    # 2e passe : par date ± 1 et noms d'équipes, sans exiger le score (prolongations)
    ours_by_teams = defaultdict(list)
    for i, r in ours.iterrows():
        ours_by_teams[(r.comp, r.home, r.away)].append((r.date, i))
    out = {}
    for r in fx.itertuples():
        h, a = team_map.get(r.home_api_id), team_map.get(r.away_api_id)
        if h is None or a is None:
            continue
        opts = [i for d, i in ours_by_teams.get((r.comp, h, a), []) if abs((d - r.date).days) <= 1]
        if len(opts) == 1:
            out[r.fid] = opts[0]
    return out, team_map, fx


def absence_features(matches):
    """Ajoute à matches : nb d'absents confirmés / incertains par équipe (NaN si pas de données)."""
    fid2idx, team_map, fx = link(matches)
    inj = api_injuries()
    covered = set(inj.fid)  # matchs dont la liste de blessures existe
    cnt = (inj.assign(miss=(inj.type == "Missing Fixture").astype(int),
                      quest=(inj.type == "Questionable").astype(int))
           .groupby(["fid", "team_api_id"])[["miss", "quest"]].sum())
    df = matches.copy()
    for c in ["home_miss", "away_miss", "home_quest", "away_quest"]:
        df[c] = float("nan")
    fxi = fx.set_index("fid")
    for fid, idx in fid2idx.items():
        if fid not in covered:
            continue
        r = fxi.loc[fid]
        for side, tid in (("home", r.home_api_id), ("away", r.away_api_id)):
            v = cnt.loc[(fid, tid)] if (fid, tid) in cnt.index else pd.Series({"miss": 0, "quest": 0})
            df.at[idx, f"{side}_miss"] = v["miss"]
            df.at[idx, f"{side}_quest"] = v["quest"]
    df["api_fid"] = pd.Series({idx: fid for fid, idx in fid2idx.items()})
    stats = dict(api_matches=len(fx), linked=len(fid2idx), with_injuries=int(df.home_miss.notna().sum()),
                 teams_mapped=len(team_map))
    return df, team_map, stats
