"""Tests unitaires des règles R-01 à R-10 : un cas nominal et un cas limite par règle.

Cas limite = valeur exactement au seuil (atteint) et juste en dessous (non atteint).
"""

from __future__ import annotations

import pytest

from floodguard_risk import Config
from floodguard_risk.features import level_from
from floodguard_risk.rules import RuleInputs, apply_rules

EPS = 1e-3


def run(
    cfg: Config,
    h: float | None = 3.0,
    v: float | None = 0.0,
    i: float | None = 0.0,
    p3: float | None = 0.0,
    water: bool = True,
    rain: bool = True,
) -> tuple[int, list[str]]:
    r = apply_rules(RuleInputs(h=h, v=v, i=i, p3=p3), water_usable=water, rain_usable=rain, cfg=cfg)
    return r.proposed, [x.rule for x in r.reasons]


# ---------------------------------------------------------------- level_from (R-03)
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, 0),
        (0.0, 0),
        (7.999, 0),
        (8.0, 1),
        (14.999, 1),
        (15.0, 2),
        (21.999, 2),
        (22.0, 3),
        (99.0, 3),
    ],
)
def test_level_from_water_boundaries(cfg: Config, value: float | None, expected: int) -> None:
    assert level_from(value, cfg.thresholds.water_cm) == expected


def test_level_from_ignores_float_noise(cfg: Config) -> None:
    assert level_from(0.8 - 1e-12, cfg.thresholds.rise_cm_min) == 2


# ---------------------------------------------------------------- R-01 / R-03
def test_r01_r03_nominal_water_is_base_level(cfg: Config) -> None:
    level, rules = run(cfg, h=18.4)
    assert level == 2
    assert rules[:2] == ["R-01", "R-03"]


@pytest.mark.parametrize(
    ("h", "expected"),
    [(8.0, 1), (8.0 - EPS, 0), (15.0, 2), (15.0 - EPS, 1), (22.0, 3), (22.0 - EPS, 2)],
)
def test_r03_boundaries(cfg: Config, h: float, expected: int) -> None:
    assert run(cfg, h=h)[0] == expected


# ---------------------------------------------------------------- R-02
def test_r02_nominal_p3_alert_raises_to_1(cfg: Config) -> None:
    level, rules = run(cfg, p3=60.0)
    assert level == 1 and "R-02" in rules


def test_r02_p3_danger_raises_to_2(cfg: Config) -> None:
    assert run(cfg, p3=120.0)[0] == 2


@pytest.mark.parametrize(
    ("p3", "expected"), [(50.0, 1), (50.0 - EPS, 0), (100.0, 2), (100.0 - EPS, 1)]
)
def test_r02_boundaries(cfg: Config, p3: float, expected: int) -> None:
    assert run(cfg, p3=p3)[0] == expected


def test_r02_raises_by_one_step_at_most(cfg: Config) -> None:
    # N_P = 3 ne donne jamais 3 à lui seul.
    assert run(cfg, h=3.0, p3=500.0)[0] == 2


# ---------------------------------------------------------------- R-04
def test_r04_nominal_intense_rain_alone_gives_1(cfg: Config) -> None:
    level, rules = run(cfg, i=40.0)
    assert level == 1 and "R-04" in rules


@pytest.mark.parametrize(("i", "expected"), [(10.0, 1), (10.0 - EPS, 0)])
def test_r04_boundaries(cfg: Config, i: float, expected: int) -> None:
    assert run(cfg, i=i)[0] == expected


# ---------------------------------------------------------------- R-05
def test_r05_nominal_fast_rise_escalates(cfg: Config) -> None:
    level, rules = run(cfg, h=16.0, v=1.0)
    assert level == 3 and "R-05" in rules


def test_r05_needs_base_at_least_1(cfg: Config) -> None:
    assert run(cfg, h=3.0, v=5.0)[0] == 0


@pytest.mark.parametrize(("v", "expected"), [(0.8, 2), (0.8 - EPS, 1)])
def test_r05_boundaries(cfg: Config, v: float, expected: int) -> None:
    assert run(cfg, h=9.0, v=v)[0] == expected


def test_r05_capped_at_3(cfg: Config) -> None:
    assert run(cfg, h=30.0, v=5.0)[0] == 3


# ---------------------------------------------------------------- R-06
def test_r06_nominal_rain_and_rise_give_alert(cfg: Config) -> None:
    level, rules = run(cfg, h=3.0, i=12.0, v=1.0)
    # R-04 -> 1, R-05 -> 2, R-06 -> max(2, 2)
    assert level == 2 and "R-06" in rules


@pytest.mark.parametrize(
    ("i", "v", "expected"), [(10.0, 0.8, 2), (10.0 - EPS, 0.8, 0), (10.0, 0.8 - EPS, 1)]
)
def test_r06_boundaries(cfg: Config, i: float, v: float, expected: int) -> None:
    assert run(cfg, h=3.0, i=i, v=v)[0] == expected


# ---------------------------------------------------------------- R-07
@pytest.mark.parametrize("h", [3.0, 9.0, 16.0, 25.0])
def test_r07_never_below_water_level(cfg: Config, h: float) -> None:
    n_h = level_from(h, cfg.thresholds.water_cm)
    assert run(cfg, h=h, v=-3.0, i=0.0, p3=0.0)[0] >= n_h


# ---------------------------------------------------------------- R-09
def test_r09_nominal_water_sensor_down_uses_rain_only(cfg: Config) -> None:
    r = apply_rules(
        RuleInputs(h=30.0, v=5.0, i=40.0, p3=120.0), water_usable=False, rain_usable=True, cfg=cfg
    )
    assert r.proposed == 2  # h=30 ignoré ; R-02 (P3 danger) -> 2 ; plafond 2
    assert r.degraded
    assert "R-09" in [x.rule for x in r.reasons]


@pytest.mark.parametrize(("p3", "expected"), [(100.0, 2), (100.0 - EPS, 1)])
def test_r09_boundaries(cfg: Config, p3: float, expected: int) -> None:
    assert run(cfg, h=None, p3=p3, i=0.0, water=False)[0] == expected


# ---------------------------------------------------------------- R-10
def test_r10_nominal_rain_sensor_down_uses_h_and_v(cfg: Config) -> None:
    r = apply_rules(
        RuleInputs(h=16.0, v=1.0, i=100.0, p3=500.0), water_usable=True, rain_usable=False, cfg=cfg
    )
    assert r.proposed == 3  # R-05 sur h et v ; la pluie est ignorée
    assert r.degraded
    assert "R-10" in [x.rule for x in r.reasons]
    assert r.partials.n_i == 0 and r.partials.n_p == 0


@pytest.mark.parametrize(("h", "expected"), [(8.0, 1), (8.0 - EPS, 0)])
def test_r10_boundaries(cfg: Config, h: float, expected: int) -> None:
    assert run(cfg, h=h, i=100.0, p3=500.0, rain=False)[0] == expected


def test_every_rules_result_has_a_reason(cfg: Config) -> None:
    for water, rain in [(True, True), (True, False), (False, True)]:
        r = apply_rules(
            RuleInputs(h=1.0, v=0.0, i=0.0, p3=0.0), water_usable=water, rain_usable=rain, cfg=cfg
        )
        assert r.reasons
