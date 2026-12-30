"""Motifs d'absence d'API-Sports (`/injuries`, champ `player.reason`) ramenés à des codes stables.

API-Sports renvoie le motif en anglais libre (« Knee Injury », « Red Card »…). L'API publie à côté
du texte d'origine un code (`reason_code`) que les apps traduisent ; un motif absent de la table
garde un code nul, l'app affiche alors le texte d'origine, et l'ingestion le journalise pour qu'on
complète la table. La table reprend les 41 motifs observés dans la base de développement (plan
gratuit, 29/12/2026), plus dix de même forme (poignet, coude, côtes, adducteurs, virus…), puis
les vingt-deux relevés par la répétition générale sur toutes les réponses du plan gratuit
(30/12/2026, issue #119), dont deux synonymes de codes existants (`ALIASES`).

Ajouter un code : l'ajouter ici (au `Literal` et à `REASONS`), puis `pnpm gen:api` et sa traduction
dans `apps/mobile/src/lib/messages.ts` (le typage refuse un code non traduit). Un autre libellé
d'un motif déjà codé va dans `ALIASES`, sans nouveau code.
"""

import re
from typing import Literal, get_args

AbsenceReasonCode = Literal[
    "injury",
    "knock",
    "contusion",
    "muscle_injury",
    "ligament_injury",
    "head_injury",
    "concussion",
    "jaw_injury",
    "broken_nose",
    "neck_injury",
    "shoulder_injury",
    "chest_injury",
    "rib_injury",
    "abdominal_injury",
    "back_injury",
    "lower_back_injury",
    "arm_injury",
    "broken_arm",
    "elbow_injury",
    "wrist_injury",
    "hand_injury",
    "finger_injury",
    "hip_injury",
    "groin_injury",
    "adductor_injury",
    "thigh_injury",
    "hamstring_injury",
    "leg_injury",
    "broken_leg",
    "knee_injury",
    "calf_injury",
    "achilles_tendon_injury",
    "ankle_injury",
    "broken_ankle",
    "heel_injury",
    "foot_injury",
    "toe_injury",
    "surgery",
    "illness",
    "virus",
    "health_problems",
    "lacking_match_fitness",
    "rest",
    "suspended",
    "red_card",
    "yellow_cards",
    "coach_decision",
    "inactive",
    "loan_agreement",
    "international_duty",
    "personal_reasons",
    "shin_injury",
    "tendon_injury",
    "collarbone_injury",
    "broken_collarbone",
    "broken_rib",
    "abdominal_strain",
    "hernia",
    "pelvis_injury",
    "buttock_injury",
    "forearm_injury",
    "broken_hand",
    "face_injury",
    "eye_injury",
    "broken_jawbone",
    "broken_cheekbone",
    "broken_calfbone",
    "heart_problems",
    "stomach_disorder",
    "convalescence",
    "doping",
]

# Code -> libellé d'API-Sports (comparé sans tenir compte de la casse ni des espaces).
REASONS: dict[AbsenceReasonCode, str] = {
    "injury": "Injury",
    "knock": "Knock",
    "contusion": "Contusion",
    "muscle_injury": "Muscle Injury",
    "ligament_injury": "Ligament Injury",
    "head_injury": "Head Injury",
    "concussion": "Concussion",
    "jaw_injury": "Jaw Injury",
    "broken_nose": "Broken Nose",
    "neck_injury": "Neck Injury",
    "shoulder_injury": "Shoulder Injury",
    "chest_injury": "Chest Injury",
    "rib_injury": "Rib Injury",
    "abdominal_injury": "Abdominal Injury",
    "back_injury": "Back Injury",
    "lower_back_injury": "Lower Back Injury",
    "arm_injury": "Arm Injury",
    "broken_arm": "Broken Arm",
    "elbow_injury": "Elbow Injury",
    "wrist_injury": "Wrist Injury",
    "hand_injury": "Hand Injury",
    "finger_injury": "Finger Injury",
    "hip_injury": "Hip Injury",
    "groin_injury": "Groin Injury",
    "adductor_injury": "Adductor Injury",
    "thigh_injury": "Thigh Injury",
    "hamstring_injury": "Hamstring Injury",
    "leg_injury": "Leg Injury",
    "broken_leg": "Broken Leg",
    "knee_injury": "Knee Injury",
    "calf_injury": "Calf Injury",
    "achilles_tendon_injury": "Achilles Tendon Injury",
    "ankle_injury": "Ankle Injury",
    "broken_ankle": "Broken Ankle",
    "heel_injury": "Heel Injury",
    "foot_injury": "Foot Injury",
    "toe_injury": "Toe Injury",
    "surgery": "Surgery",
    "illness": "Illness",
    "virus": "Virus",
    "health_problems": "Health problems",
    "lacking_match_fitness": "Lacking Match Fitness",
    "rest": "Rest",
    "suspended": "Suspended",
    "red_card": "Red Card",
    "yellow_cards": "Yellow Cards",
    "coach_decision": "Coach's decision",
    "inactive": "Inactive",
    "loan_agreement": "Loan agreement",
    "international_duty": "International duty",
    "personal_reasons": "Personal Reasons",
    "shin_injury": "Shin Injury",
    "tendon_injury": "Tendon Injury",
    "collarbone_injury": "Collarbone Injury",
    "broken_collarbone": "Broken Collarbone",
    "broken_rib": "Broken Rib",
    "abdominal_strain": "Abdominal Strain",
    "hernia": "Hernia",
    "pelvis_injury": "Pelvis Injury",
    "buttock_injury": "Buttock Injury",
    "forearm_injury": "Forearm Injury",
    "broken_hand": "Broken Hand",
    "face_injury": "Face Injury",
    "eye_injury": "Eye Injury",
    "broken_jawbone": "Broken Jawbone",
    "broken_cheekbone": "Broken Cheekbone",
    "broken_calfbone": "Broken Calfbone",
    "heart_problems": "Heart Problems",
    "stomach_disorder": "Stomach Disorder",
    "convalescence": "Convalescence",
    "doping": "Doping",
}

# Autres libellés d'API-Sports pour un motif déjà codé.
ALIASES: dict[str, AbsenceReasonCode] = {
    "Ribs Injury": "rib_injury",
    "National Selection": "international_duty",
}


def normalize(text: str) -> str:
    """Forme de comparaison : minuscules, apostrophes droites, espaces réduits, sans point final."""
    text = text.replace("\u2019", "'").replace("\u2018", "'").casefold()
    return re.sub(r"\s+", " ", text).strip().rstrip(".").strip()


_BY_TEXT: dict[str, AbsenceReasonCode] = {
    **{normalize(label): code for label, code in ALIASES.items()},
    **{normalize(label): code for code, label in REASONS.items()},
}

CODES: frozenset[str] = frozenset(get_args(AbsenceReasonCode))


def reason_code(text: str | None) -> AbsenceReasonCode | None:
    """Code du motif ; None s'il est absent ou inconnu (l'app affiche le texte d'origine)."""
    if not isinstance(text, str):
        return None
    return _BY_TEXT.get(normalize(text))


def unknown_reason(text: str | None) -> str | None:
    """Motif non vide absent de la table, tronqué pour le journal ; None sinon."""
    if not isinstance(text, str) or not text.strip() or reason_code(text) is not None:
        return None
    return normalize(text)[:80]
