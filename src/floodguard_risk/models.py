"""Modèles de données : contrat d'entrée (mesure) et contrat de sortie (décision).

Les structures sont de simples ``dataclasses`` (pas de dépendance lourde) afin
de faciliter un portage en C++ sur ESP32 (NFR-06).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import IntEnum, StrEnum
from typing import Any

ENGINE_VERSION = "0.1.0"


class RiskLevel(IntEnum):
    """Les quatre niveaux de risque (TRD §4.2)."""

    NORMAL = 0
    VIGILANCE = 1
    ALERTE = 2
    DANGER = 3

    @property
    def label(self) -> str:
        """Libellé transmis à D5 et D6 (NORMAL, VIGILANCE, ALERTE, DANGER)."""
        return self.name


class SensorState(StrEnum):
    """État déclaré par le nœud pour un capteur (contrat d'entrée)."""

    OK = "OK"
    FAULT = "FAULT"
    ABSENT = "ABSENT"


class DataQuality(StrEnum):
    """Qualité de la donnée d'un capteur pour la décision courante (contrat de sortie).

    ``OK``, ``FAULT`` et ``ABSENT`` recopient l'état déclaré ; ``OUTLIER`` signale une
    valeur écartée par R-12 ; ``NO_DATA`` signale l'absence de mesure récente (R-11).
    """

    OK = "OK"
    FAULT = "FAULT"
    ABSENT = "ABSENT"
    OUTLIER = "OUTLIER"
    NO_DATA = "NO_DATA"


class Status(StrEnum):
    """Statut de la décision (contrat de sortie)."""

    NOMINAL = "NOMINAL"
    DEGRADE = "DEGRADE"
    DONNEES_INSUFFISANTES = "DONNEES_INSUFFISANTES"
    MESURE_REJETEE = "MESURE_REJETEE"


@dataclass(frozen=True)
class SensorStatus:
    """États déclarés des capteurs de niveau d'eau et de pluie."""

    water: SensorState
    rain: SensorState


@dataclass(frozen=True)
class Measurement:
    """Mesure validée (contrat d'entrée).

    ``water_level_cm`` peut valoir ``None`` uniquement si le capteur de niveau
    n'est pas déclaré ``OK``.
    """

    node_id: str
    seq: int
    ts: datetime
    water_level_cm: float | None
    sensor_status: SensorStatus
    rain_mm_h: float | None = None
    rain_pulses: int | None = None
    battery_v: float | None = None


@dataclass(frozen=True)
class Reason:
    """Justification élémentaire d'une décision : règle citée et texte lisible."""

    rule: str
    text: str

    def to_dict(self) -> dict[str, str]:
        """Sérialise la raison au format du contrat de sortie."""
        return {"rule": self.rule, "text": self.text}


@dataclass(frozen=True)
class Indicators:
    """Indicateurs dérivés (``None`` si non calculables)."""

    water_level_smooth_cm: float | None = None
    rise_rate_cm_min: float | None = None
    rain_intensity_mm_h: float | None = None
    rain_1h_mm: float | None = None
    rain_3h_mm: float | None = None
    rain_24h_mm: float | None = None

    def to_dict(self) -> dict[str, float | None]:
        """Sérialise les indicateurs (arrondis à 3 décimales pour l'affichage)."""

        def r(x: float | None) -> float | None:
            return None if x is None else round(x, 3)

        return {
            "water_level_smooth_cm": r(self.water_level_smooth_cm),
            "rise_rate_cm_min": r(self.rise_rate_cm_min),
            "rain_intensity_mm_h": r(self.rain_intensity_mm_h),
            "rain_1h_mm": r(self.rain_1h_mm),
            "rain_3h_mm": r(self.rain_3h_mm),
            "rain_24h_mm": r(self.rain_24h_mm),
        }


@dataclass(frozen=True)
class LevelChangeEvent:
    """Événement de changement de niveau pour D5 et D6 (FR-12)."""

    node_id: str
    ts: datetime
    previous_level: int
    new_level: int
    cause: str

    def to_dict(self) -> dict[str, Any]:
        """Sérialise l'événement."""
        return {
            "node_id": self.node_id,
            "ts": format_ts(self.ts),
            "previous_level": self.previous_level,
            "new_level": self.new_level,
            "cause": self.cause,
        }


@dataclass(frozen=True)
class Decision:
    """Décision du moteur (contrat de sortie)."""

    node_id: str
    ts: datetime | None
    level: int
    status: Status
    level_changed: bool
    previous_level: int
    reasons: tuple[Reason, ...]
    indicators: Indicators
    data_quality_water: DataQuality
    data_quality_rain: DataQuality
    config_version: str
    engine_version: str = ENGINE_VERSION
    seq: int | None = None
    technical_alert: bool = False
    event: LevelChangeEvent | None = field(default=None, compare=False)

    @property
    def label(self) -> str:
        """Libellé du niveau."""
        return RiskLevel(self.level).label

    @property
    def rules(self) -> list[str]:
        """Identifiants des règles citées, sans doublon, dans l'ordre d'apparition."""
        seen: list[str] = []
        for r in self.reasons:
            if r.rule not in seen:
                seen.append(r.rule)
        return seen

    def to_dict(self) -> dict[str, Any]:
        """Sérialise la décision au format JSON du contrat de sortie."""
        return {
            "node_id": self.node_id,
            "seq": self.seq,
            "ts": format_ts(self.ts) if self.ts else None,
            "level": self.level,
            "label": self.label,
            "status": self.status.value,
            "level_changed": self.level_changed,
            "previous_level": self.previous_level,
            "reasons": [r.to_dict() for r in self.reasons],
            "indicators": self.indicators.to_dict(),
            "data_quality": {
                "water": self.data_quality_water.value,
                "rain": self.data_quality_rain.value,
            },
            "technical_alert": self.technical_alert,
            "config_version": self.config_version,
            "engine_version": self.engine_version,
        }


def format_ts(ts: datetime) -> str:
    """Formate un horodatage en ISO 8601 UTC avec le suffixe ``Z``."""
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
