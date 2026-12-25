"""Importance des joueurs (saison N-1) et absences pondérées par match.

Pour un match de la saison N, chaque absent confirmé pèse selon ce qu'il représentait
pour son équipe en saison N-1 (aucune donnée de la saison en cours : pas de fuite).

Variables par équipe et par match :
- abs_gk, abs_def, abs_mid, abs_att : somme des parts de temps de jeu des absents, par poste
  (1,0 = un joueur qui avait joué toutes les minutes de son équipe) ;
- abs_ga : part des buts + passes décisives de l'équipe que représentaient les absents.
Les joueurs incertains comptent pour moitié. Chaque variable est ensuite exprimée en
écart à la normale récente de l'équipe (10 matchs précédents).
"""
import glob
import json
import os
import re
import pandas as pd

API2 = os.environ.get("PROTO_API_PLAYERS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw", "apisports2", "api_cache"))
BIG5 = {39, 140, 135, 78, 61}
GROUP = {"Goalkeeper": "gk", "Defender": "def", "Midfielder": "mid", "Attacker": "att"}
FEATS = ["abs_gk", "abs_def", "abs_mid", "abs_att", "abs_ga"]


def player_season_stats():
    rows = []
    for f in glob.glob(os.path.join(API2, "players__*.json")):
        b = json.load(open(f, encoding="utf-8"))
        if b.get("errors"):
            continue
        for x in b["response"]:
            pid = x["player"]["id"]
            for st in x["statistics"]:
                if st["league"]["id"] not in BIG5:
                    continue
                g = st["games"]
                rows.append(dict(season=st["league"]["season"], pid=pid, team=st["team"]["id"],
                                 pos=g.get("position"), minutes=g.get("minutes") or 0,
                                 goals=st["goals"].get("total") or 0, assists=st["goals"].get("assists") or 0))
    df = pd.DataFrame(rows).drop_duplicates(["season", "pid", "team"])
    # parts au sein de l'équipe
    df["min_share"] = df.minutes / df.groupby(["season", "team"]).minutes.transform("max").clip(lower=1)
    ga = df.goals + df.assists
    df["ga_share"] = ga / ga.groupby([df.season, df.team]).transform("sum").clip(lower=1)
    # un joueur passé par 2 équipes : on garde ses parts cumulées, son poste principal
    agg = df.sort_values("minutes").groupby(["season", "pid"]).agg(
        pos=("pos", "last"), min_share=("min_share", "sum"), ga_share=("ga_share", "sum"), minutes=("minutes", "sum"))
    agg["min_share"] = agg.min_share.clip(upper=1.0)
    return agg.reset_index()


def weighted_absences(df_matches, fid2idx, fx, inj):
    """Ajoute les variables abs_* (domicile/extérieur, valeurs brutes) aux matchs reliés."""
    stats = player_season_stats().set_index(["season", "pid"])
    fxi = fx.set_index("fid")
    df = df_matches.copy()
    for side in ("home", "away"):
        for f in FEATS:
            df[f"{side}_{f}"] = float("nan")
    inj = inj[inj.type.isin(["Missing Fixture", "Questionable"])]
    weight = (inj.type == "Missing Fixture").map({True: 1.0, False: 0.5})
    inj = inj.assign(w=weight)
    groups = {k: g for k, g in inj.groupby(["fid", "team_api_id"])}
    covered = set(inj.fid)
    for fid, idx in fid2idx.items():
        if fid not in covered:
            continue
        r = fxi.loc[fid]
        season = int(df.at[idx, "season"][:4])
        for side, tid in (("home", r.home_api_id), ("away", r.away_api_id)):
            tot = dict.fromkeys(FEATS, 0.0)
            g = groups.get((fid, tid))
            if g is not None:
                for pid, w in zip(g.player_id, g.w):
                    key = (season - 1, pid)
                    if key not in stats.index:
                        continue
                    s = stats.loc[key]
                    grp = GROUP.get(s.pos)
                    if grp:
                        tot[f"abs_{grp}"] += w * s.min_share
                    tot["abs_ga"] += w * s.ga_share
            for f in FEATS:
                df.at[idx, f"{side}_{f}"] = tot[f]
    return df


def add_dev(df, feats=FEATS, window=10):
    """Écart de chaque variable à la normale récente de l'équipe (0 si inconnu)."""
    df = df.copy()
    parts = []
    for side in ("home", "away"):
        p = pd.DataFrame({"idx": df.index, "date": df.date, "team": df[side], "side": side})
        for f in feats:
            p[f] = df[f"{side}_{f}"].values
        parts.append(p)
    long = pd.concat(parts).dropna(subset=[feats[0]]).sort_values(["team", "date"])
    for f in feats:
        prev = long.groupby("team")[f].transform(lambda s: s.shift(1).rolling(window, min_periods=3).mean())
        long[f + "_dev"] = (long[f] - prev).fillna(0.0)
    for side in ("home", "away"):
        part = long[long.side == side].set_index("idx")
        for f in feats:
            df[f"{side}_{f}_dev"] = part[f + "_dev"].reindex(df.index).fillna(0.0)
    return df
