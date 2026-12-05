"""Les 12 scénarios de référence comparés à la vérité terrain (données SIMULÉES)."""

from __future__ import annotations

from functools import cache

import pytest

from floodguard_risk import Config, load_config
from sim.run_validation import (
    detection_delays,
    gap_violations,
    max_changes_per_minute,
    parasitic_changes,
    recall,
)
from sim.scenarios import SCENARIOS, generate, get_scenario
from sim.simulate import Record, run_scenario

CFG: Config = load_config()


@cache
def records(sid: str) -> list[Record]:
    return run_scenario(get_scenario(sid), CFG)


def test_generator_is_reproducible() -> None:
    sc = get_scenario("S06")
    a = [s.payload for s in generate(sc, CFG)]
    b = [s.payload for s in generate(sc, CFG)]
    assert a == b
    assert all(p is None or p["simulated"] is True for p in a)


def test_unknown_scenario() -> None:
    with pytest.raises(KeyError):
        get_scenario("S99")


@pytest.mark.parametrize("sid", [sc.sid for sc in SCENARIOS])
def test_every_decision_has_reasons(sid: str) -> None:  # AC-08
    assert all(r.decision is None or r.decision.reasons for r in records(sid))


@pytest.mark.parametrize("sid", [sc.sid for sc in SCENARIOS])
def test_level3_never_missed_and_ge2_recall(sid: str) -> None:  # AC-01, AC-02
    h3, n3 = recall(records(sid), 3, grace=True)
    assert h3 == n3
    h2, n2 = recall(records(sid), 2, grace=True)
    assert n2 == 0 or h2 / n2 >= 0.95


def test_s01_normal() -> None:
    assert {r.level for r in records("S01")} == {0}


def test_s02_light_rain_no_alert() -> None:
    assert max(r.level for r in records("S02")) <= 1


def test_s03_short_shower_max_1_then_back_to_0() -> None:
    recs = records("S03")
    assert max(r.level for r in recs) == 1
    assert recs[-1].level == 0


def test_s04_progressive_0_1_2() -> None:
    changes = [
        (r.decision.previous_level, r.level) for r in records("S04") if r.changed and r.decision
    ]
    assert changes == [(0, 1), (1, 2)]


def test_s05_level3_detected_within_one_minute() -> None:  # AC-03
    recs = records("S05")
    assert max(r.level for r in recs) == 3
    delays = detection_delays(recs, CFG)
    assert delays and max(delays) <= 60


@pytest.mark.parametrize("sid", ["S06", "S09"])
def test_no_parasitic_change(sid: str) -> None:  # AC-04
    recs = records(sid)
    assert parasitic_changes(recs) == []
    assert max_changes_per_minute(recs) <= 1


def test_s07_water_fault_degraded_capped() -> None:
    recs = records("S07")
    after = [r for r in recs if r.step.t_s >= 6 * 60]
    assert all(r.status == "DEGRADE" for r in after)
    assert max(r.level for r in recs) <= 2
    assert max(r.level for r in recs) == 2


def test_s08_rain_fault_degraded_on_h_and_v() -> None:
    recs = records("S08")
    after = [r for r in recs if r.step.t_s >= 16 * 60]
    assert all(r.status == "DEGRADE" and "R-10" in r.rules for r in after)
    assert recs[-1].level == 2


def test_s10_decrue_one_step_at_a_time() -> None:
    downs = [
        (r.decision.previous_level, r.level)
        for r in records("S10")
        if r.changed and r.decision and r.level < r.decision.previous_level
    ]
    assert downs == [(3, 2), (2, 1), (1, 0)]


def test_s11_never_lowered_during_gaps() -> None:  # AC-05
    res = gap_violations(records("S11"), get_scenario("S11"), CFG)
    assert res["violations"] == 0
    assert res["gaps_flagged_insufficient"] == res["gaps"]


def test_s12_rise_without_rain() -> None:
    recs = records("S12")
    assert max(r.level for r in recs) == 3
    assert all(r.status == "NOMINAL" for r in recs)
    assert not any(rule in r.rules for r in recs for rule in ("R-02", "R-04", "R-06"))
