"""Validation des entrées (FR-02).

Deux familles de contrôles :

* **Contrôles structurels et temporels** (codes ``V-xx``) : champs obligatoires, types,
  énumérations, horodatage non futur et croissant, doublons. Une mesure qui échoue est
  **rejetée** (statut ``MESURE_REJETEE``) avec un motif et ne modifie pas l'état.
* **Contrôles de plausibilité** (règle ``R-12``) : valeur hors plage physique ou saut
  trop grand. Seule la *valeur* fautive est écartée ; le reste de la mesure est utilisé
  (voir ``docs/decisions.md``, D-007). Ces contrôles sont faits dans :mod:`engine`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from .config import Config
from .models import Measurement, SensorState, SensorStatus

MAX_NODE_ID_LENGTH = 64


@dataclass(frozen=True)
class ValidationIssue:
    """Motif de rejet d'une mesure."""

    code: str
    text: str


class InvalidMeasurement(ValueError):
    """Levée par :func:`parse_measurement` quand la mesure est mal formée."""

    def __init__(self, issue: ValidationIssue) -> None:
        super().__init__(f"{issue.code}: {issue.text}")
        self.issue = issue


def _fail(code: str, text: str) -> InvalidMeasurement:
    return InvalidMeasurement(ValidationIssue(code, text))


def _is_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def parse_timestamp(value: Any) -> datetime:
    """Analyse un horodatage ISO 8601 ; il doit porter un fuseau (``Z`` ou décalage)."""
    if not isinstance(value, str) or not value:
        raise _fail("V-05", "horodatage « ts » absent ou non textuel")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        ts = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _fail("V-05", f"horodatage « ts » illisible : {value!r}") from exc
    if ts.tzinfo is None:
        raise _fail("V-05", "horodatage « ts » sans fuseau (UTC attendu, suffixe Z)")
    return ts.astimezone(UTC)


def _optional_number(raw: Mapping[str, Any], key: str) -> float | None:
    value = raw.get(key)
    if value is None:
        return None
    if not _is_number(value):
        raise _fail("V-03", f"« {key} » doit être un nombre fini (reçu {value!r})")
    return float(value)


def parse_measurement(raw: Any) -> Measurement:
    """Vérifie la structure d'une mesure brute (dict JSON) et la convertit.

    Lève :class:`InvalidMeasurement` avec un code ``V-xx`` si la mesure est mal formée.
    """
    if not isinstance(raw, Mapping):
        raise _fail("V-01", "la mesure doit être un objet JSON")

    for key in ("node_id", "seq", "ts", "sensor_status"):
        if key not in raw or raw[key] is None:
            raise _fail("V-02", f"champ obligatoire « {key} » manquant")

    node_id = raw["node_id"]
    if not isinstance(node_id, str) or not node_id.strip() or len(node_id) > MAX_NODE_ID_LENGTH:
        raise _fail("V-03", "« node_id » doit être une chaîne non vide (64 caractères max.)")

    seq = raw["seq"]
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise _fail("V-03", f"« seq » doit être un entier >= 0 (reçu {seq!r})")

    ts = parse_timestamp(raw["ts"])

    status_raw = raw["sensor_status"]
    if not isinstance(status_raw, Mapping):
        raise _fail("V-03", "« sensor_status » doit être un objet {water, rain}")
    states: dict[str, SensorState] = {}
    for key in ("water", "rain"):
        value = status_raw.get(key)
        try:
            if not isinstance(value, str):
                raise ValueError(value)
            states[key] = SensorState(value)
        except ValueError as exc:
            raise _fail(
                "V-04", f"sensor_status.{key} invalide : {value!r} (OK, FAULT ou ABSENT)"
            ) from exc
    sensor_status = SensorStatus(water=states["water"], rain=states["rain"])

    if "water_level_cm" not in raw and sensor_status.water is SensorState.OK:
        raise _fail("V-02", "champ obligatoire « water_level_cm » manquant")
    water = _optional_number(raw, "water_level_cm")
    if water is None and sensor_status.water is SensorState.OK:
        raise _fail("V-02", "« water_level_cm » nul alors que le capteur est déclaré OK")

    rain_mm_h = _optional_number(raw, "rain_mm_h")
    pulses_raw = raw.get("rain_pulses")
    rain_pulses: int | None = None
    if pulses_raw is not None:
        if isinstance(pulses_raw, bool) or not isinstance(pulses_raw, int):
            raise _fail("V-03", f"« rain_pulses » doit être un entier (reçu {pulses_raw!r})")
        rain_pulses = pulses_raw

    battery = _optional_number(raw, "battery_v")

    return Measurement(
        node_id=node_id,
        seq=seq,
        ts=ts,
        water_level_cm=water,
        sensor_status=sensor_status,
        rain_mm_h=rain_mm_h,
        rain_pulses=rain_pulses,
        battery_v=battery,
    )


def check_temporal(
    m: Measurement,
    *,
    now: datetime,
    last_ts: datetime | None,
    last_seq: int | None,
    seen_seqs: set[int],
    cfg: Config,
) -> ValidationIssue | None:
    """Contrôles dépendant de l'état : horodatage non futur, doublon, ordre.

    Un numéro de séquence inférieur au dernier reçu mais avec un horodatage plus récent
    est interprété comme un redémarrage du nœud (compteur remis à zéro) et accepté.
    """
    if m.ts > now + timedelta(seconds=cfg.validation.max_future_skew_s):
        return ValidationIssue("V-06", f"horodatage dans le futur ({m.ts.isoformat()})")
    if m.seq in seen_seqs and not is_restart(m, last_ts, last_seq):
        return ValidationIssue("V-07", f"doublon : séquence {m.seq} déjà reçue pour {m.node_id}")
    if last_ts is not None and m.ts <= last_ts:
        return ValidationIssue(
            "V-08",
            f"horodatage non croissant ({m.ts.isoformat()} <= {last_ts.isoformat()}) :"
            " mesure en retard ou dupliquée",
        )
    return None


def is_restart(m: Measurement, last_ts: datetime | None, last_seq: int | None) -> bool:
    """Indique si la mesure signale un redémarrage du nœud (séquence remise à zéro)."""
    return last_seq is not None and last_ts is not None and m.seq < last_seq and m.ts > last_ts


def in_range(value: float, bounds: tuple[float, float]) -> bool:
    """Indique si ``value`` est dans la plage physique ``[min, max]``."""
    return bounds[0] <= value <= bounds[1]
