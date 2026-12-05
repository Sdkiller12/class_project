"""Tests par propriétés (hypothesis).

* le niveau reste toujours entre 0 et 3 ;
* à pluie constante, le niveau ne diminue jamais quand h croît ;
* aucune exception sur des entrées arbitraires.
"""

from __future__ import annotations

from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from floodguard_risk import Config, RiskEngine, load_config
from floodguard_risk.rules import RuleInputs, apply_rules

from ..conftest import NOW, measure

CFG: Config = load_config()

finite = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False)
maybe = st.none() | finite


@given(h=maybe, v=maybe, i=maybe, p3=maybe, water=st.booleans(), rain=st.booleans())
def test_rules_level_always_in_range(
    h: float | None, v: float | None, i: float | None, p3: float | None, water: bool, rain: bool
) -> None:
    r = apply_rules(RuleInputs(h=h, v=v, i=i, p3=p3), water_usable=water, rain_usable=rain, cfg=CFG)
    assert 0 <= r.proposed <= 3
    assert r.reasons or not (water or rain)


@given(
    h1=st.floats(0, 60),
    dh=st.floats(0, 60),
    v=st.floats(-5, 5),
    i=st.floats(0, 300),
    p3=st.floats(0, 500),
    rain=st.booleans(),
)
def test_rules_monotonic_in_h(
    h1: float, dh: float, v: float, i: float, p3: float, rain: bool
) -> None:
    def lv(h: float) -> int:
        return apply_rules(
            RuleInputs(h=h, v=v, i=i, p3=p3), water_usable=True, rain_usable=rain, cfg=CFG
        ).proposed

    assert lv(h1 + dh) >= lv(h1)


@settings(max_examples=40, deadline=None)
@given(
    h0=st.floats(0, 30),
    rate=st.floats(0, 3),
    rain=st.floats(0, 120),
    n=st.integers(5, 80),
)
def test_engine_never_decreases_when_h_rises_at_constant_rain(
    h0: float, rate: float, rain: float, n: int
) -> None:
    engine = RiskEngine(CFG)
    previous = 0
    for k in range(n):
        h = min(h0 + rate * k / 6.0, 59.0)  # rate en cm/min, pas de 10 s
        d = engine.evaluate(measure(k, round(h, 3), rain), now=NOW)
        assert 0 <= d.level <= 3
        assert d.level >= previous
        previous = d.level


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=20),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=12), children, max_size=5)
    ),
    max_leaves=12,
)


@settings(max_examples=300, deadline=None)
@given(payload=json_values)
def test_no_exception_on_arbitrary_input(payload: Any) -> None:
    d = RiskEngine(CFG).evaluate(payload, now=NOW)
    assert 0 <= d.level <= 3 and d.reasons


field_values = (
    st.none()
    | st.booleans()
    | st.integers(-(10**6), 10**6)
    | st.floats()
    | st.text(max_size=25)
    | st.dictionaries(
        st.sampled_from(["water", "rain"]),
        st.sampled_from(["OK", "FAULT", "ABSENT", "?"]) | st.none(),
    )
)


@settings(max_examples=300, deadline=None)
@given(
    fields=st.dictionaries(
        st.sampled_from(
            [
                "node_id",
                "seq",
                "ts",
                "water_level_cm",
                "rain_mm_h",
                "rain_pulses",
                "sensor_status",
                "battery_v",
            ]
        ),
        field_values,
    ),
    k=st.integers(0, 50),
)
def test_no_exception_on_mutated_measurements(fields: dict[str, Any], k: int) -> None:
    engine = RiskEngine(CFG)
    engine.evaluate(measure(0, 10.0), now=NOW)
    d = engine.evaluate({**measure(k + 1, 10.0), **fields}, now=NOW)
    assert 0 <= d.level <= 3 and d.reasons
    assert d.to_dict()["level"] == d.level
