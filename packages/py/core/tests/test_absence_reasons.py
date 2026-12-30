"""Codes des motifs d'absence (motifs synthétiques ou libellés de la table, règle 11)."""

from typing import get_args

import pytest

from statpulse_core.absence_reasons import (
    ALIASES,
    CODES,
    REASONS,
    AbsenceReasonCode,
    normalize,
    reason_code,
    unknown_reason,
)


def test_every_code_has_a_label_and_labels_are_distinct() -> None:
    assert set(get_args(AbsenceReasonCode)) == set(REASONS) == CODES
    assert len({normalize(label) for label in REASONS.values()}) == len(REASONS)
    # un synonyme ne masque aucun libellé et vise un code existant
    labels = {normalize(label) for label in REASONS.values()}
    assert not labels & {normalize(alias) for alias in ALIASES}
    assert set(ALIASES.values()) <= CODES


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Knee Injury", "knee_injury"),
        ("knee injury", "knee_injury"),  # casse
        ("  Knee   Injury. ", "knee_injury"),  # espaces, point final
        ("Coach\u2019s decision", "coach_decision"),  # apostrophe typographique
        ("Broken ankle", "broken_ankle"),
        ("Red Card", "red_card"),
        ("Broken calfbone", "broken_calfbone"),
        ("ribs injury", "rib_injury"),  # synonymes
        ("National selection", "international_duty"),
    ],
)
def test_known_reasons_get_their_code(text: str, code: str) -> None:
    assert reason_code(text) == code
    assert unknown_reason(text) is None


@pytest.mark.parametrize("text", [None, "", "   "])
def test_empty_reasons_have_no_code_and_are_not_logged(text: str | None) -> None:
    assert reason_code(text) is None
    assert unknown_reason(text) is None


def test_unknown_reasons_keep_no_code_and_are_reported_truncated() -> None:
    assert reason_code("Synthetic Elbow Strain") is None
    assert unknown_reason("Synthetic  Elbow Strain") == "synthetic elbow strain"
    assert unknown_reason("X" * 300) == "x" * 80
