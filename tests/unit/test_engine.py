"""Tests du moteur avec état : R-08, R-11, R-12, hystérésis, validation, sorties."""

from __future__ import annotations

import json
from datetime import timedelta

from floodguard_risk import Config, RiskEngine, Status
from floodguard_risk.hysteresis import HysteresisState, apply_hysteresis
from floodguard_risk.models import DataQuality, Measurement, SensorState, SensorStatus
from floodguard_risk.validation import parse_timestamp

from ..conftest import NOW, T0, feed, measure, ts


def levels(decisions: list) -> list[int]:  # type: ignore[type-arg]
    return [d.level for d in decisions]


# ---------------------------------------------------------------- contrat de sortie
def test_output_contract_fields(engine: RiskEngine) -> None:
    d = engine.evaluate(measure(0, 18.4, 12.0), now=NOW).to_dict()
    for key in (
        "node_id",
        "ts",
        "level",
        "label",
        "status",
        "level_changed",
        "previous_level",
        "reasons",
        "indicators",
        "data_quality",
        "config_version",
        "engine_version",
    ):
        assert key in d
    for key in (
        "water_level_smooth_cm",
        "rise_rate_cm_min",
        "rain_1h_mm",
        "rain_3h_mm",
        "rain_24h_mm",
    ):
        assert key in d["indicators"]
    assert d["config_version"] == "0.1.0"
    assert d["label"] in ("NORMAL", "VIGILANCE", "ALERTE", "DANGER")
    json.dumps(d)  # sérialisable


# ---------------------------------------------------------------- confirmation hausse
def test_up_requires_two_consecutive_samples(engine: RiskEngine) -> None:
    out = feed(engine, [measure(k, 10.0) for k in range(3)])
    assert levels(out) == [0, 1, 1]
    assert out[0].rules[-1] == "H-01"
    assert out[1].level_changed and out[1].previous_level == 0
    assert out[1].event is not None and out[1].event.new_level == 1


def test_up_streak_broken_resets_confirmation(engine: RiskEngine) -> None:
    out = feed(engine, [measure(0, 10.0), measure(1, 3.0), measure(2, 3.0), measure(3, 10.0)])
    # médiane : 10, 6.5, 3, 3 -> jamais deux propositions >= 1 consécutives
    assert levels(out) == [0, 0, 0, 0]


def test_fast_jump_is_escalated_by_r05(engine: RiskEngine) -> None:
    # Un saut 10 -> 16 cm donne une vitesse élevée : R-05 propose 3 (exempté d'anti-oscillation)
    series = [measure(k, 10.0) for k in range(3)] + [measure(k, 16.0) for k in range(3, 12)]
    out = feed(engine, series)
    assert out[-1].level == 3
    assert any("R-05" in d.rules for d in out)


def test_anti_oscillation_delays_second_up_change(cfg: Config) -> None:
    state = HysteresisState()
    levels_seen = []
    proposals = [1, 1, 2, 2, 2, 2, 2, 2, 2, 2]
    for k, p in enumerate(proposals):
        r = apply_hysteresis(
            state, p, h=10.0, ts=T0 + timedelta(seconds=10 * k), level3_confirmed=False, cfg=cfg
        )
        levels_seen.append(r.level)
        if k in (3, 4, 5, 6):
            assert r.reasons[0].rule == "H-03"
    # 1 confirmé à k=1 ; 2 confirmé dès k=3 mais différé jusqu'à k=7 (60 s après)
    assert levels_seen == [0, 1, 1, 1, 1, 1, 1, 2, 2, 2]


def test_up_to_three_exempt_from_anti_oscillation(cfg: Config) -> None:
    state = HysteresisState()
    out = [
        apply_hysteresis(
            state, p, h=16.0, ts=T0 + timedelta(seconds=10 * k), level3_confirmed=False, cfg=cfg
        ).level
        for k, p in enumerate([1, 1, 3, 3])
    ]
    assert out == [0, 1, 1, 3]


# ---------------------------------------------------------------- R-08
def test_r08_level3_on_two_of_three(engine: RiskEngine) -> None:
    out = feed(engine, [measure(0, 23.0), measure(1, 23.5)])
    assert levels(out) == [0, 3]
    assert "R-08" in out[1].rules


def test_r08_boundary_exactly_at_threshold(engine: RiskEngine) -> None:
    out = feed(engine, [measure(0, 22.0), measure(1, 22.0)])
    assert out[1].level == 3


def test_r08_boundary_just_below(engine: RiskEngine) -> None:
    out = feed(engine, [measure(0, 21.99), measure(1, 21.99), measure(2, 21.99)])
    assert max(levels(out)) == 2
    assert all("R-08" not in d.rules for d in out)


def test_r08_bypasses_anti_oscillation(engine: RiskEngine) -> None:
    series = [measure(k, 10.0) for k in range(2)] + [measure(2, 23.0), measure(3, 23.0)]
    out = feed(engine, series)
    assert out[1].level == 1 and out[3].level == 3  # 20 s après le précédent changement


# ---------------------------------------------------------------- hystérésis baisse
def test_down_one_step_after_hold_time(engine: RiskEngine, cfg: Config) -> None:
    series = [measure(k, 16.0) for k in range(3)]
    series += [measure(k, 5.0) for k in range(3, 80)]
    out = feed(engine, series)
    assert out[2].level == 2
    first_down = next(k for k, d in enumerate(out) if k > 2 and d.level_changed)
    assert out[first_down].level == 1  # un seul cran
    # h < 13.5 depuis k=4 (médiane) ; 5 min = 30 pas de 10 s
    assert first_down - 4 >= cfg.stability.min_hold_down_min * 6
    later = [d for d in out[first_down + 1 :] if d.level_changed]
    assert later and later[0].level == 0


def test_down_blocked_inside_hysteresis_margin(engine: RiskEngine) -> None:
    # Niveau 2 puis h = 14 cm : sous le seuil 15 mais au-dessus de 15 x 0,9 = 13,5.
    series = [measure(k, 16.0) for k in range(3)] + [measure(k, 14.0) for k in range(3, 70)]
    out = feed(engine, series)
    assert out[-1].level == 2
    assert any("bloquée" in r.text for r in out[-1].reasons)


def test_down_boundary_margin(engine: RiskEngine) -> None:
    # Juste sous la marge (13,49 cm) : la baisse finit par se produire.
    series = [measure(k, 16.0) for k in range(3)] + [measure(k, 13.49) for k in range(3, 70)]
    assert feed(engine, series)[-1].level == 1


def test_down_counter_reset_when_h_goes_back_up(engine: RiskEngine) -> None:
    series = [measure(k, 16.0) for k in range(3)]
    for k in range(3, 120):
        series.append(measure(k, 16.0 if k % 20 == 0 else 5.0))
    out = feed(engine, series)
    # Une remontée isolée est filtrée par la médiane : la baisse a bien lieu.
    assert min(levels(out[3:])) < 2


# ---------------------------------------------------------------- R-09 / R-10 en moteur
def test_r09_water_fault_degraded_and_capped(engine: RiskEngine) -> None:
    series = [measure(k, None, 120.0, water_status="FAULT") for k in range(5)]
    out = feed(engine, series)
    assert all(d.status is Status.DEGRADE for d in out)
    assert all("R-09" in d.rules for d in out)
    assert max(levels(out)) <= 2
    assert out[-1].data_quality_water is DataQuality.FAULT
    assert out[-1].technical_alert


def test_r09_level_not_lowered_without_water(engine: RiskEngine) -> None:
    series = [measure(k, 16.0) for k in range(3)]
    series += [measure(k, None, 0.0, water_status="FAULT") for k in range(3, 80)]
    out = feed(engine, series)
    assert out[-1].level == 2  # jamais abaissé sans mesure du niveau d'eau (C2)


def test_r10_rain_fault_degraded(engine: RiskEngine) -> None:
    series = [measure(k, 16.0, None, rain_status="FAULT") for k in range(3)]
    out = feed(engine, series)
    assert out[-1].status is Status.DEGRADE and out[-1].level == 2
    assert "R-10" in out[-1].rules
    assert out[-1].indicators.rain_3h_mm is None


# ---------------------------------------------------------------- R-11
def test_r11_both_sensors_invalid_keeps_level(engine: RiskEngine) -> None:
    series = [measure(k, 16.0) for k in range(3)]
    series += [
        measure(k, None, None, water_status="FAULT", rain_status="ABSENT") for k in range(3, 50)
    ]
    out = feed(engine, series)
    assert out[-1].level == 2
    assert out[-1].status is Status.DONNEES_INSUFFISANTES
    assert out[-1].technical_alert and "R-11" in out[-1].rules


def test_r11_tick_after_silence(engine: RiskEngine, cfg: Config) -> None:
    feed(engine, [measure(k, 16.0) for k in range(3)])
    last = T0 + timedelta(seconds=20)
    # exactement 3 x Ts : encore frais ; au-delà : données insuffisantes
    assert engine.tick("FG-TEST-01", last + timedelta(seconds=cfg.stale_after_s)) is None
    d = engine.tick("FG-TEST-01", last + timedelta(seconds=cfg.stale_after_s + 1))
    assert d is not None and d.status is Status.DONNEES_INSUFFISANTES and d.level == 2
    assert engine.tick("UNKNOWN", last) is None


def test_r11_resume_after_gap_resets_down_counter(engine: RiskEngine) -> None:
    series = [measure(k, 16.0) for k in range(3)] + [measure(k, 5.0) for k in range(3, 30)]
    feed(engine, series)
    state = engine.state("FG-TEST-01")
    assert state is not None and state.hyst.down_count > 0
    d = engine.evaluate(measure(60, 5.0), now=NOW)  # 5 min de trou
    assert "R-11" in d.rules and d.level == 2
    assert state.hyst.down_count == 1


# ---------------------------------------------------------------- R-12
def test_r12_isolated_jump_discarded(engine: RiskEngine) -> None:
    out = feed(engine, [measure(k, 5.0) for k in range(4)] + [measure(4, 25.0), measure(5, 5.0)])
    assert out[4].data_quality_water is DataQuality.OUTLIER
    assert "R-12" in out[4].rules
    assert out[4].indicators.water_level_smooth_cm == 5.0
    assert max(levels(out)) == 0


def test_r12_jump_boundary(engine: RiskEngine) -> None:
    # exactement 15 cm : accepté ; 15,01 cm : écarté
    out = feed(engine, [measure(0, 5.0), measure(1, 20.0)])
    assert out[1].data_quality_water is DataQuality.OK
    engine.reset()
    out = feed(engine, [measure(0, 5.0), measure(1, 20.01)])
    assert out[1].data_quality_water is DataQuality.OUTLIER


def test_r12_three_same_direction_jumps_accepted(engine: RiskEngine) -> None:
    series = [measure(k, 5.0) for k in range(3)] + [measure(k, 26.0) for k in range(3, 6)]
    out = feed(engine, series)
    assert [d.data_quality_water for d in out[3:]] == [DataQuality.OUTLIER] * 2 + [DataQuality.OK]
    assert out[5].level == 3  # changement réel accepté, R-08 immédiat
    assert any("changement réel accepté" in r.text for r in out[5].reasons)


def test_r12_direction_change_restarts_count(engine: RiskEngine) -> None:
    series = [measure(k, 20.0) for k in range(3)]
    series += [measure(3, 40.0), measure(4, 2.0), measure(5, 40.0)]
    out = feed(engine, series)
    assert all(d.data_quality_water is DataQuality.OUTLIER for d in out[3:])


def test_r12_out_of_physical_range(engine: RiskEngine) -> None:
    out = feed(engine, [measure(0, 5.0), measure(1, 999.0), measure(2, -50.0)])
    assert out[1].data_quality_water is DataQuality.OUTLIER
    assert out[2].data_quality_water is DataQuality.OUTLIER
    assert out[2].status is Status.NOMINAL  # la dernière valeur valide est récente


def test_r12_rain_out_of_range(engine: RiskEngine) -> None:
    out = feed(engine, [measure(0, 5.0, 5000.0), measure(1, 5.0, 0.0, rain_pulses=99999)])
    assert out[0].data_quality_rain is DataQuality.OUTLIER
    assert out[1].data_quality_rain is DataQuality.OUTLIER


def test_persistent_outlier_water_becomes_degraded(engine: RiskEngine) -> None:
    out = feed(engine, [measure(0, 5.0, 1.0)] + [measure(k, 999.0, 1.0) for k in range(1, 6)])
    assert out[-1].status is Status.DEGRADE and "R-09" in out[-1].rules


# ---------------------------------------------------------------- validation (FR-02)
def test_rejections_do_not_change_state(engine: RiskEngine) -> None:
    feed(engine, [measure(k, 10.0) for k in range(3)])
    state = engine.state("FG-TEST-01")
    assert state is not None
    before = (state.level, state.last_seq, len(state.water_values))
    bad = [
        measure(1, 30.0),  # doublon
        {**measure(5, 30.0), "ts": ts(1)},  # horodatage en arrière
        {**measure(6, 30.0), "ts": "2099-01-01T00:00:00Z"},  # futur
        {"node_id": "FG-TEST-01", "seq": 7},
        "pas un objet",
    ]
    codes = []
    for b in bad:
        d = engine.evaluate(b, now=NOW)
        assert d.status is Status.MESURE_REJETEE and d.reasons
        codes.append(d.rules[0])
    assert codes == ["V-07", "V-08", "V-06", "V-02", "V-01"]
    assert (state.level, state.last_seq, len(state.water_values)) == before


def test_node_restart_accepted(engine: RiskEngine) -> None:
    feed(engine, [measure(k, 5.0) for k in range(100, 103)])
    d = engine.evaluate({**measure(1, 5.0), "ts": ts(110)}, now=NOW)
    assert d.status is Status.NOMINAL and "INFO" in d.rules


def test_unknown_node_rejected_keeps_default(engine: RiskEngine) -> None:
    d = engine.evaluate({"seq": 1}, now=NOW)
    assert d.node_id == "INCONNU" and d.level == 0


def test_measurement_object_accepted(engine: RiskEngine) -> None:
    m = Measurement(
        node_id="N",
        seq=1,
        ts=parse_timestamp(ts(0)),
        water_level_cm=None,
        sensor_status=SensorStatus(SensorState.OK, SensorState.OK),
        rain_mm_h=1.0,
    )
    d = engine.evaluate(m, now=NOW)
    assert d.data_quality_water is DataQuality.NO_DATA


def test_rain_ok_without_values_is_no_data(engine: RiskEngine) -> None:
    d = engine.evaluate(measure(0, 5.0, None), now=NOW)
    assert d.data_quality_rain is DataQuality.NO_DATA and d.status is Status.DEGRADE


# ---------------------------------------------------------------- indicateurs
def test_rise_rate_and_rain_cumulative(engine: RiskEngine) -> None:
    series = [measure(k, 5.0 + 0.1 * k, 36.0) for k in range(40)]  # 0,6 cm/min ; 36 mm/h
    d = feed(engine, series)[-1]
    assert d.indicators.rise_rate_cm_min is not None
    assert abs(d.indicators.rise_rate_cm_min - 0.6) < 1e-6
    # 40 pas de 10 s à 36 mm/h = 0,1 mm par pas -> 4 mm
    assert d.indicators.rain_1h_mm is not None
    assert abs(d.indicators.rain_1h_mm - 4.0) < 1e-6


def test_pulses_give_intensity_and_cumulative(engine: RiskEngine, cfg: Config) -> None:
    series = [measure(k, 5.0, None, rain_pulses=1) for k in range(60)]  # 0,2 mm / 10 s
    d = feed(engine, series)[-1]
    assert d.indicators.rain_1h_mm is not None
    assert abs(d.indicators.rain_1h_mm - 60 * cfg.features.rain_mm_per_pulse) < 1e-6
    assert d.indicators.rain_intensity_mm_h is not None
    assert abs(d.indicators.rain_intensity_mm_h - 72.0) < 1e-6  # 12 mm en 10 min


def test_replay_rebuilds_state(engine: RiskEngine, cfg: Config) -> None:
    history = [measure(k, 16.0) for k in range(5)]
    feed(engine, history)
    other = RiskEngine(cfg)
    other.replay(history)
    s1, s2 = engine.state("FG-TEST-01"), other.state("FG-TEST-01")
    assert s1 is not None and s2 is not None
    assert (s1.level, s1.last_seq) == (s2.level, s2.last_seq)
    assert other.node_ids() == ["FG-TEST-01"]
