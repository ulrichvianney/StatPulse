"""Aides de la ligne de commande : lecture de `--as-of` et affichage d'un pronostic."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from statpulse_core import clock


def parse_as_of(text: str | None, now: datetime | None = None) -> datetime:
    """`--as-of` : un instant ISO (UTC si sans fuseau) ou une date seule.

    Une date seule désigne la **fin** de ce jour UTC (minuit suivant) : « la veille du match »
    signifie « tout ce qui était connu à la fin de la veille ». Sans valeur : maintenant.
    """
    if not text:
        return (now or clock.now()).astimezone(UTC)
    if len(text) == 10:
        day = datetime.fromisoformat(text).replace(tzinfo=UTC)
        return day + timedelta(days=1)
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def pct(value: float) -> str:
    return f"{100 * value:.1f} %".replace(".", ",")


def num(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def signed(value: float) -> str:
    return f"{value:+.1f}".replace(".", ",")


CONFIDENCE = {"low": "faible", "medium": "moyenne", "high": "élevée"}
QUALITY_NOTES = {
    "sot_missing_fallback_to_A": "tirs cadrés insuffisants : modèle de repli sans tirs cadrés (A)",
    "elo_map_fallback": "conversion Elo calée sur tout l'historique disponible",
}
CONFIDENCE_CAPS = {
    "fallback_model_A": "repli sur le modèle A",
    "short_history": "moins de 2 saisons d'historique",
    "elo_map_small": "conversion Elo calée sur moins de 500 matchs",
    "not_in_previous_season": "équipe promue ou absente de la saison précédente",
    "lineups_unknown_near_kickoff": "compositions inconnues à moins d'une heure du match",
}
AVAILABILITY = {"observed": "vues avant le match", "estimated": "estimées (rejeu)", None: "non"}


def _caps(caps: list[str]) -> str:
    if not caps:
        return ""
    return " (plafonnée : " + ", ".join(CONFIDENCE_CAPS.get(c, c) for c in caps) + ")"


def render_text(output: dict[str, Any]) -> str:
    fx, pred, expl = output["fixture"], output["prediction"], output["explanation"]
    dq = pred["data_quality"]
    home = fx["home"]["name"] or fx["home"]["key"]
    away = fx["away"]["name"] or fx["away"]["key"]
    score = pred["most_likely_score"]
    lines = [
        f"Match {fx['id']} : {home} - {away} (coup d'envoi {fx['kickoff']})",
        f"Données connues au {output['as_of']} · modèle {output['model_version']}",
        "",
        f"1N2 : {home} {pct(pred['p_home'])} · nul {pct(pred['p_draw'])} · "
        f"{away} {pct(pred['p_away'])}",
        f"Double chance : 1N {pct(pred['p_home_or_draw'])} · N2 {pct(pred['p_draw_or_away'])}"
        f" · 12 {pct(pred['p_home_or_away'])}",
        f"Plus de 2,5 buts : {pct(pred['p_over_25'])} · moins de 2,5 buts : "
        f"{pct(pred['p_under_25'])}",
        f"Les deux équipes marquent : {pct(pred['p_btts'])}",
        f"Score le plus probable : {score[0]}-{score[1]} ({pct(pred['most_likely_score_p'])}) · "
        f"buts attendus {num(pred['expected_goals_home'])} - {num(pred['expected_goals_away'])}",
        f"Confiance : {CONFIDENCE[pred['confidence']]}" + _caps(dq.get("confidence_caps") or []),
        "",
        "Qualité des données :",
        f"  modèle de buts {dq['goal_model']} · matchs avec tirs cadrés "
        f"{dq['sot_matches_home']} / {dq['sot_matches_away']} · historique "
        f"{dq['history_matches_home']} / {dq['history_matches_away']} matchs",
        "  absences connues : "
        f"domicile {AVAILABILITY.get(dq.get('absences_availability_home'), 'non')}, "
        f"extérieur {AVAILABILITY.get(dq.get('absences_availability_away'), 'non')}",
        f"  saisons d'historique {dq.get('seasons_home', 0)} / {dq.get('seasons_away', 0)} · "
        f"conversion Elo sur {dq.get('elo_map_matches', 0)} matchs",
    ]
    for note in dq["notes"]:
        label = QUALITY_NOTES.get(note, note)
        lines.append(f"  - {label}")
    lines += [
        "",
        f"Pourquoi (points de probabilité de victoire de {home}, positif = en sa faveur) :",
    ]
    for f in expl["factors"]:
        lines.append(f"  {signed(f['points']):>6}  {f['label_fr']}")
        for p in f["detail"].get("players", []):
            lines.append(f"  {signed(p['points']):>6}      · {p['label_fr']}")
    if expl["absences_in_model"]:
        lines.append(
            "  (les absences expliquent le pronostic sans entrer dans la probabilité publiée)"
        )
    return "\n".join(lines)
