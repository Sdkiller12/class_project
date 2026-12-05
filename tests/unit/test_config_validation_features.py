"""Tests de la configuration, de la validation des entrées et des indicateurs."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from floodguard_risk.config import DEFAULT_CONFIG_PATH, ConfigError, config_from_dict, load_config
from floodguard_risk.features import RollingSum, linear_slope, median
from floodguard_risk.validation import InvalidMeasurement, parse_measurement, parse_timestamp

from ..conftest import measure

RAW: dict[str, Any] = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- configuration
def test_default_config_values_match_trd() -> None:
    cfg = load_config()
    assert cfg.version == "0.1.0"
    assert cfg.thresholds.water_cm == (8, 15, 22)
    assert cfg.thresholds.rain_mm_h == (2.5, 10, 30)
    assert cfg.thresholds.rain_3h_mm == (20, 50, 100)
    assert cfg.thresholds.rise_cm_min == (0.2, 0.8, 2.0)
    assert cfg.stability.confirm_up_samples == 2
    assert cfg.stability.confirm_down_samples == 6
    assert cfg.stability.max_jump_cm == 15
    assert cfg.stale_after_s == 30


def test_config_env_var_and_missing_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    alt = tmp_path / "alt.yaml"
    raw = copy.deepcopy(RAW)
    raw["version"] = "9.9.9"
    alt.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setenv("FLOODGUARD_CONFIG", str(alt))
    assert load_config().version == "9.9.9"
    with pytest.raises(ConfigError):
        load_config(tmp_path / "absent.yaml")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("version",), ""),
        (("thresholds", "water_cm"), [8, 15]),
        (("thresholds", "water_cm"), [15, 8, 22]),
        (("thresholds", "water_cm"), [8, "x", 22]),
        (("stability", "confirm_up_samples"), 0),
        (("stability", "hysteresis_pct"), 150),
        (("stability", "level3_confirm_hits"), 5),
        (("stability", "max_jump_cm"), True),
        (("degraded", "max_level_without_water_sensor"), 7),
        (("physical_limits", "water_level_cm"), [10, 0]),
        (("physical_limits", "rain_mm_h"), [0]),
        (("features",), "pas un dict"),
    ],
)
def test_invalid_config_rejected(path: tuple[str, ...], value: Any) -> None:
    raw = copy.deepcopy(RAW)
    target = raw
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ConfigError):
        config_from_dict(raw)


def test_config_must_be_mapping() -> None:
    with pytest.raises(ConfigError):
        config_from_dict([])  # type: ignore[arg-type]


# ---------------------------------------------------------------- validation
def test_parse_valid_measurement() -> None:
    m = parse_measurement(measure(1, 18.4, 12.0, rain_pulses=3, battery_v=3.92))
    assert m.water_level_cm == 18.4 and m.rain_pulses == 3 and m.ts.tzinfo is not None


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"node_id": ""}, "V-03"),
        ({"node_id": 12}, "V-03"),
        ({"seq": -1}, "V-03"),
        ({"seq": True}, "V-03"),
        ({"seq": 1.5}, "V-03"),
        ({"ts": "hier"}, "V-05"),
        ({"ts": 12}, "V-05"),
        ({"ts": "2026-11-15T12:00:00"}, "V-05"),
        ({"sensor_status": "OK"}, "V-03"),
        ({"sensor_status": {"water": "OK"}}, "V-04"),
        ({"water_level_cm": "12"}, "V-03"),
        ({"water_level_cm": float("nan")}, "V-03"),
        ({"water_level_cm": None}, "V-02"),
        ({"rain_mm_h": float("inf")}, "V-03"),
        ({"rain_pulses": 1.5}, "V-03"),
        ({"battery_v": "3.9"}, "V-03"),
    ],
)
def test_parse_rejections(change: dict[str, Any], code: str) -> None:
    raw = {**measure(1), **change}
    with pytest.raises(InvalidMeasurement) as exc:
        parse_measurement(raw)
    assert exc.value.issue.code == code


def test_missing_water_field_when_sensor_ok() -> None:
    raw = measure(1)
    del raw["water_level_cm"]
    with pytest.raises(InvalidMeasurement):
        parse_measurement(raw)


def test_water_may_be_null_when_sensor_fault() -> None:
    m = parse_measurement(measure(1, None, water_status="FAULT"))
    assert m.water_level_cm is None


def test_timestamp_offset_converted_to_utc() -> None:
    ts = parse_timestamp("2026-11-15T13:00:00+01:00")
    assert ts == datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


# ---------------------------------------------------------------- indicateurs
def test_median() -> None:
    assert median([3.0]) == 3.0
    assert median([1.0, 5.0]) == 3.0
    assert median([9.0, 1.0, 5.0]) == 5.0
    with pytest.raises(ValueError):
        median([])


def test_linear_slope() -> None:
    assert linear_slope([(0.0, 1.0), (1.0, 3.0), (2.0, 5.0)]) == pytest.approx(2.0)
    assert linear_slope([(0.0, 1.0)]) is None
    assert linear_slope([(1.0, 1.0), (1.0, 2.0)]) is None


def test_rolling_sum_window() -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    rs = RollingSum(60.0)
    for k in range(10):
        rs.add(t0 + timedelta(seconds=10 * k), 1.0)
    assert rs.total == 6.0 and len(rs) == 6
    rs.expire(t0 + timedelta(hours=1))
    assert rs.total == 0.0 and len(rs) == 0
