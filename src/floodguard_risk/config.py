"""Chargement et vérification de la configuration (seuils et paramètres).

Les seuils ne sont JAMAIS écrits en dur dans le code : ils sont lus depuis
``config/thresholds.yaml`` (FR-10). La version de configuration est recopiée
dans chaque décision.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

#: Variable d'environnement permettant de désigner un autre fichier de configuration.
CONFIG_ENV_VAR = "FLOODGUARD_CONFIG"

#: Emplacement par défaut : ``<racine du dépôt>/config/thresholds.yaml``.
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "thresholds.yaml"


class ConfigError(ValueError):
    """Erreur de configuration (fichier absent, champ manquant, valeur incohérente)."""


Triple = tuple[float, float, float]


@dataclass(frozen=True)
class Thresholds:
    """Seuils (vigilance, alerte, danger) de chaque indicateur."""

    water_cm: Triple
    rain_mm_h: Triple
    rain_3h_mm: Triple
    rise_cm_min: Triple


@dataclass(frozen=True)
class Stability:
    """Paramètres de confirmation, d'hystérésis et d'anti-oscillation."""

    confirm_up_samples: int
    hysteresis_pct: float
    confirm_down_samples: int
    min_hold_down_min: float
    min_change_interval_s: float
    level3_confirm_hits: int
    level3_confirm_window: int
    max_jump_cm: float
    outlier_accept_count: int


@dataclass(frozen=True)
class Degraded:
    """Paramètres du mode dégradé (R-09, R-11)."""

    max_level_without_water_sensor: int
    missing_data_factor: float


@dataclass(frozen=True)
class Features:
    """Paramètres du calcul des indicateurs dérivés."""

    smoothing_samples: int
    rise_window_s: float
    rise_min_samples: int
    rise_min_span_s: float
    rain_mm_per_pulse: float
    pulse_intensity_window_s: float
    max_rain_integration_gap_s: float


@dataclass(frozen=True)
class PhysicalLimits:
    """Plages physiques admissibles (au-delà : valeur aberrante, R-12)."""

    water_level_cm: tuple[float, float]
    rain_mm_h: tuple[float, float]
    rain_pulses: tuple[int, int]
    battery_v: tuple[float, float]


@dataclass(frozen=True)
class ValidationParams:
    """Paramètres de validation des entrées."""

    max_future_skew_s: float
    duplicate_memory: int


@dataclass(frozen=True)
class Config:
    """Configuration complète et vérifiée du moteur."""

    version: str
    sampling_period_s: float
    thresholds: Thresholds
    stability: Stability
    degraded: Degraded
    features: Features
    physical_limits: PhysicalLimits
    validation: ValidationParams

    @property
    def stale_after_s(self) -> float:
        """Âge au-delà duquel une donnée est considérée périmée (R-11 : 3 x Ts)."""
        return self.degraded.missing_data_factor * self.sampling_period_s


def _section(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"section « {key} » absente ou invalide")
    return value


def _num(sec: dict[str, Any], key: str, *, positive: bool = True) -> float:
    value = sec.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"paramètre « {key} » absent ou non numérique")
    if positive and value <= 0:
        raise ConfigError(f"paramètre « {key} » doit être > 0 (reçu {value})")
    return float(value)


def _int(sec: dict[str, Any], key: str) -> int:
    value = sec.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"paramètre « {key} » doit être un entier > 0 (reçu {value!r})")
    return value


def _triple(sec: dict[str, Any], key: str) -> Triple:
    value = sec.get(key)
    if not isinstance(value, list) or len(value) != 3:
        raise ConfigError(f"seuils « {key} » : 3 valeurs attendues")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value):
        raise ConfigError(f"seuils « {key} » : valeurs non numériques")
    t1, t2, t3 = (float(v) for v in value)
    if not (0 < t1 < t2 < t3):
        raise ConfigError(f"seuils « {key} » : doivent être > 0 et strictement croissants")
    return (t1, t2, t3)


def _range(sec: dict[str, Any], key: str) -> tuple[float, float]:
    value = sec.get(key)
    if not isinstance(value, list) or len(value) != 2:
        raise ConfigError(f"plage « {key} » : 2 valeurs attendues")
    lo, hi = float(value[0]), float(value[1])
    if lo >= hi:
        raise ConfigError(f"plage « {key} » : min >= max")
    return (lo, hi)


def config_from_dict(raw: dict[str, Any]) -> Config:
    """Construit et vérifie une :class:`Config` à partir d'un dictionnaire (YAML lu)."""
    if not isinstance(raw, dict):
        raise ConfigError("la configuration doit être un dictionnaire")
    version = raw.get("version")
    if not isinstance(version, str) or not version:
        raise ConfigError("« version » doit être une chaîne non vide")

    th = _section(raw, "thresholds")
    st = _section(raw, "stability")
    dg = _section(raw, "degraded")
    ft = _section(raw, "features")
    pl = _section(raw, "physical_limits")
    va = _section(raw, "validation")

    stability = Stability(
        confirm_up_samples=_int(st, "confirm_up_samples"),
        hysteresis_pct=_num(st, "hysteresis_pct", positive=False),
        confirm_down_samples=_int(st, "confirm_down_samples"),
        min_hold_down_min=_num(st, "min_hold_down_min", positive=False),
        min_change_interval_s=_num(st, "min_change_interval_s", positive=False),
        level3_confirm_hits=_int(st, "level3_confirm_hits"),
        level3_confirm_window=_int(st, "level3_confirm_window"),
        max_jump_cm=_num(st, "max_jump_cm"),
        outlier_accept_count=_int(st, "outlier_accept_count"),
    )
    if not 0 <= stability.hysteresis_pct < 100:
        raise ConfigError("hysteresis_pct doit être dans [0, 100[")
    if stability.level3_confirm_hits > stability.level3_confirm_window:
        raise ConfigError("level3_confirm_hits ne peut pas dépasser level3_confirm_window")

    degraded = Degraded(
        max_level_without_water_sensor=int(_num(dg, "max_level_without_water_sensor")),
        missing_data_factor=_num(dg, "missing_data_factor"),
    )
    if not 1 <= degraded.max_level_without_water_sensor <= 3:
        raise ConfigError("max_level_without_water_sensor doit être entre 1 et 3")

    pulses = _range(pl, "rain_pulses")
    return Config(
        version=version,
        sampling_period_s=_num(raw, "sampling_period_s"),
        thresholds=Thresholds(
            water_cm=_triple(th, "water_cm"),
            rain_mm_h=_triple(th, "rain_mm_h"),
            rain_3h_mm=_triple(th, "rain_3h_mm"),
            rise_cm_min=_triple(th, "rise_cm_min"),
        ),
        stability=stability,
        degraded=degraded,
        features=Features(
            smoothing_samples=_int(ft, "smoothing_samples"),
            rise_window_s=_num(ft, "rise_window_s"),
            rise_min_samples=_int(ft, "rise_min_samples"),
            rise_min_span_s=_num(ft, "rise_min_span_s", positive=False),
            rain_mm_per_pulse=_num(ft, "rain_mm_per_pulse"),
            pulse_intensity_window_s=_num(ft, "pulse_intensity_window_s"),
            max_rain_integration_gap_s=_num(ft, "max_rain_integration_gap_s"),
        ),
        physical_limits=PhysicalLimits(
            water_level_cm=_range(pl, "water_level_cm"),
            rain_mm_h=_range(pl, "rain_mm_h"),
            rain_pulses=(int(pulses[0]), int(pulses[1])),
            battery_v=_range(pl, "battery_v"),
        ),
        validation=ValidationParams(
            max_future_skew_s=_num(va, "max_future_skew_s", positive=False),
            duplicate_memory=_int(va, "duplicate_memory"),
        ),
    )


def load_config(path: str | Path | None = None) -> Config:
    """Charge la configuration depuis ``path``, ``$FLOODGUARD_CONFIG`` ou le fichier par défaut."""
    chosen = Path(path or os.environ.get(CONFIG_ENV_VAR) or DEFAULT_CONFIG_PATH)
    if not chosen.is_file():
        raise ConfigError(f"fichier de configuration introuvable : {chosen}")
    with chosen.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return config_from_dict(raw)
