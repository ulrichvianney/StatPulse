"""Non-régression (règle 6) : le moteur donne les mêmes probabilités que le prototype.

Le code du prototype (`research/prototype-football/`) et le moteur tournent sur le même jeu
synthétique figé ; les probabilités doivent coïncider à 1e-6 près pour A, B, C et les
variantes absences. Seules deux fonctions sont recopiées du prototype, car leur module
s'exécute à l'import : `combine` (`ensemble.py`) et `DixonColesW` (`exp_weighted.py`).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest
from engine_support import Prototype, Synthetic
from scipy import sparse

from statpulse_engine import CONFIG_A, CONFIG_B, CONFIG_C, AbsenceConfig, Predictor

TOL = 1e-6
# Fenêtre de calage Elo -> 1N2 adaptée au jeu synthétique (la saison 2022-23)
ELO_WINDOW = (datetime(2022, 7, 1), datetime(2023, 7, 1))
# Lundis après la fenêtre de calage : saison 2023-24, puis 2024-25 (avant et après 5 matchs
# avec tirs cadrés dans SYN2, pour passer par le repli sur A puis par B)
AS_OF = [
    datetime(2024, 1, 15),
    datetime(2024, 8, 26),
    datetime(2024, 9, 23),
    datetime(2024, 11, 4),
    datetime(2025, 1, 13),
]
CONFIG = replace(
    CONFIG_C,
    elo=replace(CONFIG_C.elo, map_start=ELO_WINDOW[0], map_end=ELO_WINDOW[1], map_min_matches=300),
)
# Valeurs de `ensemble_params.json` du prototype (poids B, température, biais sur le nul),
# écrites en dur pour que le test détecte un changement de configuration du moteur.
PROTOTYPE_ENSEMBLE = (0.5759997192027313, 0.920375800524894, -0.003058666632864716)
GOAL_COLUMNS = ["p_h", "p_d", "p_a", "p_ov", "p_btts", "xg_h", "xg_a"]


def proto_combine(pg: Any, pe: Any, w: float, temp: float, dbias: float) -> Any:
    """`ensemble.combine` du prototype, recopiée à l'identique."""
    lg = w * np.log(pg) + (1 - w) * np.log(pe)
    lg = lg / temp
    lg[:, 1] += dbias
    e = np.exp(lg - lg.max(1, keepdims=True))
    return e / e.sum(1, keepdims=True)


class ProtoWeighted:
    """`DixonColesW` de `exp_weighted.py`, recopiée (le module charge des données à l'import)."""

    def __new__(cls, proto: Prototype, **kw: Any) -> Any:
        feats = [f + "_dev" for f in proto.player_weights.FEATS]

        class DixonColesW(proto.model_abs.DixonColesAbs):  # type: ignore[name-defined,misc]
            def __init__(self, weighted: bool = True, **k: Any) -> None:
                super().__init__(**k)
                self.weighted = weighted

            def _extra(self, d: Any) -> Any:
                blocks = super()._extra(d)
                if self.weighted:
                    own = np.column_stack(
                        [
                            np.concatenate([d[f"home_{f}"].values, d[f"away_{f}"].values])
                            for f in feats
                        ]
                    )
                    opp = np.column_stack(
                        [
                            np.concatenate([d[f"away_{f}"].values, d[f"home_{f}"].values])
                            for f in feats
                        ]
                    )
                    blocks.append(sparse.csr_matrix(np.hstack([own, opp])))
                return blocks

        return DixonColesW(**kw)


def proto_frame(synth: Synthetic, proto: Prototype) -> Any:
    df = proto.model.add_promoted(synth.prototype_frame())
    df["res"] = proto.model.result_label(df)
    return df


def proto_elo(proto: Prototype, pdf: Any, asof: pd.Timestamp, fx: Any) -> Any:
    """Probabilités Elo du prototype pour les matchs `fx`, sans résultat postérieur à `asof`."""
    elo = proto.model.Elo()
    diff_all = elo.run(pdf)
    warm = (pdf.date >= pd.Timestamp(ELO_WINDOW[0])) & (pdf.date < pd.Timestamp(ELO_WINDOW[1]))
    elo.fit_map(diff_all[warm.values], pdf.res.values[warm.values])
    past = pdf[pdf.date < asof]
    diffs = [proto.model.Elo().run(pd.concat([past, pdf.loc[[i]]]))[-1] for i in fx.index]
    return elo.proba(np.array(diffs)).values


def assert_close(a: Any, b: Any) -> None:
    assert np.abs(np.asarray(a, dtype=float) - np.asarray(b, dtype=float)).max() < TOL


@pytest.mark.parametrize("as_of", AS_OF)
def test_goal_models_a_and_b_match_prototype(
    synth: Synthetic, prototype: Prototype, as_of: datetime
) -> None:
    pdf = proto_frame(synth, prototype)
    asof = pd.Timestamp(as_of)
    fx = pdf[(pdf.date >= asof) & (pdf.date < asof + timedelta(days=7))]
    engine = Predictor(CONFIG).fit(synth.history(as_of), as_of)
    frame = engine.fixture_frame(synth.fixtures(as_of))
    assert len(fx) == len(frame) > 0
    for cfg in (CONFIG_A, CONFIG_B):
        name = cfg.name
        ref = prototype.model.DixonColes(
            half_life=cfg.half_life, alpha=cfg.alpha, sot_weight=cfg.sot_weight
        ).fit(pdf, asof)
        assert_close(
            ref.predict(fx)[GOAL_COLUMNS].values,
            engine.goal_model(name).predict(frame)[GOAL_COLUMNS].values,
        )
        assert abs(ref.rho - engine.goal_model(name).rho) < TOL


@pytest.mark.parametrize("as_of", AS_OF)
def test_model_c_matches_prototype(synth: Synthetic, prototype: Prototype, as_of: datetime) -> None:
    pdf = proto_frame(synth, prototype)
    asof = pd.Timestamp(as_of)
    fx = pdf[(pdf.date >= asof) & (pdf.date < asof + timedelta(days=7))]
    preds = Predictor(CONFIG).fit(synth.history(as_of), as_of).predict(synth.fixtures(as_of))
    assert [p.match_id for p in preds] == list(fx.match_id)
    pe = proto_elo(prototype, pdf, asof, fx)
    ref = {
        name: prototype.model.DixonColes(
            half_life=cfg.half_life, alpha=cfg.alpha, sot_weight=cfg.sot_weight
        )
        .fit(pdf, asof)
        .predict(fx)
        for name, cfg in (("A", CONFIG_A), ("B", CONFIG_B))
    }
    # le prototype combine B ; le moteur bascule sur A quand les tirs cadrés manquent
    chosen = np.array(
        [
            ref[p.data_quality.goal_model][["p_h", "p_d", "p_a"]].values[i]
            for i, p in enumerate(preds)
        ]
    )
    expected = proto_combine(chosen, pe, *PROTOTYPE_ENSEMBLE)
    got = np.array([[p.p_home, p.p_draw, p.p_away] for p in preds])
    assert_close(expected, got)
    for i, p in enumerate(preds):
        r = ref[p.data_quality.goal_model].iloc[i]
        assert abs(p.p_over_25 - r.p_ov) < TOL
        assert abs(p.p_btts - r.p_btts) < TOL
        assert abs(p.expected_goals_home - r.xg_h) < TOL


def test_fallback_to_a_when_shots_are_missing(synth: Synthetic) -> None:
    """A tant qu'une équipe a moins de 5 matchs avec tirs cadrés, B ensuite."""
    early, late = AS_OF[1], AS_OF[3]
    first = Predictor(CONFIG).fit(synth.history(early), early).predict(synth.fixtures(early))
    assert {p.data_quality.goal_model for p in first} == {"A", "B"}
    for p in first:
        syn2 = "SYN2" in str(p.match_id) or p.data_quality.sot_matches_home < 5
        assert (p.data_quality.goal_model == "A") == (
            min(p.data_quality.sot_matches_home, p.data_quality.sot_matches_away) < 5
        ), syn2
        assert ("sot_missing_fallback_to_A" in p.data_quality.notes) == (
            p.data_quality.goal_model == "A"
        )
    later = Predictor(CONFIG).fit(synth.history(late), late).predict(synth.fixtures(late))
    assert all(p.data_quality.goal_model == "B" for p in later)


ABSENCE_VARIANTS = {
    "count": AbsenceConfig(count=True, weighted=False),
    "weighted": AbsenceConfig(count=False, weighted=True),
    "both": AbsenceConfig(count=True, weighted=True),
}


@pytest.mark.parametrize("variant", ABSENCE_VARIANTS)
@pytest.mark.parametrize("as_of", [AS_OF[0], AS_OF[3]])
def test_absence_variants_match_prototype(
    synth: Synthetic, prototype: Prototype, as_of: datetime, variant: str
) -> None:
    cfg = ABSENCE_VARIANTS[variant]
    pdf = proto_frame(synth, prototype)
    asof = pd.Timestamp(as_of)
    pdf = prototype.model_abs.add_absence_dev(pdf)
    pdf = prototype.player_weights.add_dev(pdf)
    fx = pdf[(pdf.date >= asof) & (pdf.date < asof + timedelta(days=7))]
    ref = ProtoWeighted(
        prototype,
        count=cfg.count,
        players=False,
        weighted=cfg.weighted,
        half_life=CONFIG_B.half_life,
        alpha=CONFIG_B.alpha,
        sot_weight=CONFIG_B.sot_weight,
    ).fit(pdf, asof)

    engine = Predictor(replace(CONFIG, absences=cfg), use_absences=True).fit(
        synth.history(as_of), as_of
    )
    frame = engine.fixture_frame(synth.fixtures(as_of))
    assert_close(
        ref.predict(fx)[GOAL_COLUMNS].values,
        engine.goal_model("B").predict(frame)[GOAL_COLUMNS].values,
    )
