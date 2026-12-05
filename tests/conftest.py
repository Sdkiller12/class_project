"""Fixtures communes aux tests D4 (données SIMULÉES uniquement)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from floodguard_risk import Config, RiskEngine, load_config

T0 = datetime(2026, 11, 15, 12, 0, 0, tzinfo=UTC)
NOW = T0 + timedelta(days=1)  # « maintenant » postérieur à toutes les mesures de test

MeasureFactory = Callable[..., dict[str, Any]]


@pytest.fixture(scope="session")
def cfg() -> Config:
    """Configuration du dépôt (seuils provisoires)."""
    return load_config()


@pytest.fixture
def engine(cfg: Config) -> RiskEngine:
    """Moteur neuf."""
    return RiskEngine(cfg)


def ts(k: int, period: float = 10.0) -> str:
    """Horodatage ISO du k-ième pas."""
    return (T0 + timedelta(seconds=k * period)).strftime("%Y-%m-%dT%H:%M:%SZ")


def measure(
    k: int,
    water: float | None = 5.0,
    rain: float | None = 0.0,
    *,
    water_status: str = "OK",
    rain_status: str = "OK",
    node: str = "FG-TEST-01",
    **extra: Any,
) -> dict[str, Any]:
    """Construit une mesure conforme au contrat d'entrée (pas k, période 10 s)."""
    m: dict[str, Any] = {
        "node_id": node,
        "seq": k,
        "ts": ts(k),
        "water_level_cm": water,
        "sensor_status": {"water": water_status, "rain": rain_status},
    }
    if rain is not None:
        m["rain_mm_h"] = rain
    m.update(extra)
    return m


def feed(engine: RiskEngine, series: list[dict[str, Any]]) -> list[Any]:
    """Évalue une série de mesures et renvoie les décisions."""
    return [engine.evaluate(m, now=NOW) for m in series]
