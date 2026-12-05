"""Orchestration du moteur (TRD §6.4) : validation -> indicateurs -> règles -> hystérésis.

Usage minimal ::

    from floodguard_risk import RiskEngine, load_config
    engine = RiskEngine(load_config())
    decision = engine.evaluate({"node_id": "FG-NODE-01", "seq": 1, ...})
    print(decision.to_dict())

Le moteur est *avec état* (un :class:`NodeState` par nœud). Après un redémarrage, l'état
se reconstruit en rejouant l'historique avec :meth:`RiskEngine.replay` (FR-16).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .config import Config
from .features import RollingSum, filtered_window, linear_slope, median
from .hysteresis import HysteresisState, apply_hysteresis
from .models import (
    DataQuality,
    Decision,
    Indicators,
    LevelChangeEvent,
    Measurement,
    Reason,
    SensorState,
    Status,
)
from .rules import RuleInputs, apply_rules
from .validation import (
    InvalidMeasurement,
    ValidationIssue,
    check_temporal,
    in_range,
    is_restart,
    parse_measurement,
    parse_timestamp,
)

UNKNOWN_NODE = "INCONNU"


@dataclass
class NodeState:
    """État persistant d'un nœud (fenêtres glissantes, niveau courant, compteurs)."""

    cfg: Config
    hyst: HysteresisState = field(default_factory=HysteresisState)
    last_ts: datetime | None = None
    last_seq: int | None = None
    seen_seqs: set[int] = field(default_factory=set)
    seen_order: deque[int] = field(default_factory=deque)
    water_values: deque[tuple[datetime, float]] = field(default_factory=deque)
    pending_outliers: list[tuple[datetime, float]] = field(default_factory=list)
    pending_dir: int = 0
    last_rain_ts: datetime | None = None
    rain_1h: RollingSum = field(init=False)
    rain_3h: RollingSum = field(init=False)
    rain_24h: RollingSum = field(init=False)
    pulse_window: RollingSum = field(init=False)
    last_intensity: float | None = None

    def __post_init__(self) -> None:
        self.rain_1h = RollingSum(3600.0)
        self.rain_3h = RollingSum(3 * 3600.0)
        self.rain_24h = RollingSum(24 * 3600.0)
        self.pulse_window = RollingSum(self.cfg.features.pulse_intensity_window_s)

    @property
    def level(self) -> int:
        """Niveau de risque courant."""
        return self.hyst.level

    def remember_seq(self, seq: int) -> None:
        """Mémorise un numéro de séquence (détection des doublons, mémoire bornée)."""
        self.seen_seqs.add(seq)
        self.seen_order.append(seq)
        while len(self.seen_order) > self.cfg.validation.duplicate_memory:
            self.seen_seqs.discard(self.seen_order.popleft())

    def prune_water(self, now: datetime) -> None:
        """Garde la fenêtre de pente, plus les (k-1) valeurs qui la précèdent (médiane
        glissante complète dès le premier point) et au moins les valeurs du lissage / R-08."""
        k = self.cfg.features.smoothing_samples
        keep = max(k, self.cfg.stability.level3_confirm_window)
        horizon = self.cfg.features.rise_window_s
        while (
            len(self.water_values) > keep
            and (now - self.water_values[k - 1][0]).total_seconds() > horizon
        ):
            self.water_values.popleft()


class RiskEngine:
    """Moteur de classification du risque, multi-nœuds."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._nodes: dict[str, NodeState] = {}

    # ------------------------------------------------------------------ API publique
    def state(self, node_id: str) -> NodeState | None:
        """État courant d'un nœud (``None`` si inconnu)."""
        return self._nodes.get(node_id)

    def node_ids(self) -> list[str]:
        """Identifiants des nœuds connus."""
        return list(self._nodes)

    def reset(self) -> None:
        """Oublie l'état de tous les nœuds."""
        self._nodes.clear()

    def replay(self, measurements: Iterable[Any]) -> list[Decision]:
        """Rejoue un historique de mesures (reconstruction de l'état après redémarrage)."""
        return [self.evaluate(m, now=_ts_or_none(m)) for m in measurements]

    def evaluate(self, raw: Any, now: datetime | None = None) -> Decision:
        """Évalue une mesure (dict JSON ou :class:`Measurement`) et renvoie la décision.

        Ne lève jamais d'exception pour une entrée mal formée : la mesure est rejetée
        (statut ``MESURE_REJETEE``) et l'état n'est pas modifié (FR-02).
        ``now`` sert au contrôle « horodatage non futur » (défaut : horloge UTC).
        """
        now = now or datetime.now(UTC)
        try:
            m = raw if isinstance(raw, Measurement) else parse_measurement(raw)
        except InvalidMeasurement as exc:
            return self._rejected(_raw_node_id(raw), _raw_seq(raw), None, exc.issue)

        node = self._nodes.get(m.node_id)
        issue = check_temporal(
            m,
            now=now,
            last_ts=node.last_ts if node else None,
            last_seq=node.last_seq if node else None,
            seen_seqs=node.seen_seqs if node else set(),
            cfg=self.cfg,
        )
        if issue is not None:
            return self._rejected(m.node_id, m.seq, m.ts, issue)

        if node is None:
            node = NodeState(self.cfg)
            self._nodes[m.node_id] = node
        return self._accept(node, m)

    def tick(self, node_id: str, now: datetime) -> Decision | None:
        """Contrôle de fraîcheur sans nouvelle mesure (R-11).

        Renvoie une décision ``DONNEES_INSUFFISANTES`` (niveau maintenu) si aucune mesure
        n'a été reçue depuis plus de ``3 x Ts`` ; sinon ``None`` (rien à signaler).
        """
        node = self._nodes.get(node_id)
        if node is None or node.last_ts is None:
            return None
        silence = (now - node.last_ts).total_seconds()
        if silence <= self.cfg.stale_after_s:
            return None
        node.hyst.reset_counters()
        reason = Reason(
            "R-11",
            f"Aucune mesure depuis {silence:.0f} s (> {self.cfg.stale_after_s:g} s) :"
            f" niveau {node.level} maintenu, alerte technique",
        )
        return self._hold(node_id, node, now, None, (reason,), DataQuality.NO_DATA)

    # ------------------------------------------------------------------ interne
    def _rejected(
        self, node_id: str, seq: int | None, ts: datetime | None, issue: ValidationIssue
    ) -> Decision:
        node = self._nodes.get(node_id)
        level = node.level if node else 0
        return Decision(
            node_id=node_id,
            seq=seq,
            ts=ts,
            level=level,
            status=Status.MESURE_REJETEE,
            level_changed=False,
            previous_level=level,
            reasons=(Reason(issue.code, f"Mesure rejetée : {issue.text}"),),
            indicators=Indicators(),
            data_quality_water=DataQuality.NO_DATA,
            data_quality_rain=DataQuality.NO_DATA,
            config_version=self.cfg.version,
        )

    def _hold(
        self,
        node_id: str,
        node: NodeState,
        ts: datetime,
        seq: int | None,
        reasons: tuple[Reason, ...],
        dq: DataQuality,
        dq_rain: DataQuality | None = None,
        indicators: Indicators | None = None,
    ) -> Decision:
        """Décision R-11 : niveau maintenu, jamais abaissé (C2, FR-09)."""
        return Decision(
            node_id=node_id,
            seq=seq,
            ts=ts,
            level=node.level,
            status=Status.DONNEES_INSUFFISANTES,
            level_changed=False,
            previous_level=node.level,
            reasons=reasons,
            indicators=indicators or Indicators(),
            data_quality_water=dq,
            data_quality_rain=dq_rain or dq,
            config_version=self.cfg.version,
            technical_alert=True,
        )

    def _process_water(self, node: NodeState, m: Measurement, reasons: list[Reason]) -> DataQuality:
        """Contrôle de plausibilité du niveau d'eau (R-12) et mise à jour de la fenêtre."""
        st = self.cfg.stability
        if m.sensor_status.water is not SensorState.OK or m.water_level_cm is None:
            node.pending_outliers.clear()
            if m.sensor_status.water is SensorState.OK:
                return DataQuality.NO_DATA
            return DataQuality(m.sensor_status.water.value)
        x = m.water_level_cm
        if not in_range(x, self.cfg.physical_limits.water_level_cm):
            node.pending_outliers.clear()
            lo, hi = self.cfg.physical_limits.water_level_cm
            reasons.append(
                Reason(
                    "R-12",
                    f"Niveau d'eau {x:.2f} cm hors plage physique [{lo:g}, {hi:g}] :"
                    " valeur écartée",
                )
            )
            return DataQuality.OUTLIER

        ref = node.water_values[-1] if node.water_values else None
        ref_recent = (
            ref is not None and (m.ts - ref[0]).total_seconds() <= self.cfg.features.rise_window_s
        )
        if ref is not None and ref_recent and abs(x - ref[1]) > st.max_jump_cm:
            direction = 1 if x > ref[1] else -1
            if direction != node.pending_dir:
                node.pending_outliers.clear()
                node.pending_dir = direction
            node.pending_outliers.append((m.ts, x))
            n = len(node.pending_outliers)
            if n >= st.outlier_accept_count:
                node.water_values.extend(node.pending_outliers)
                node.pending_outliers.clear()
                node.pending_dir = 0
                reasons.append(
                    Reason(
                        "R-12",
                        f"{n} écarts consécutifs de même sens (> {st.max_jump_cm:g} cm)"
                        f" : changement réel accepté (h brut {x:.2f} cm)",
                    )
                )
                return DataQuality.OK
            reasons.append(
                Reason(
                    "R-12",
                    f"Saut de {x - ref[1]:+.2f} cm (> {st.max_jump_cm:g} cm) :"
                    f" valeur aberrante écartée ({n}/{st.outlier_accept_count})",
                )
            )
            return DataQuality.OUTLIER

        node.pending_outliers.clear()
        node.pending_dir = 0
        node.water_values.append((m.ts, x))
        return DataQuality.OK

    def _process_rain(
        self, node: NodeState, m: Measurement, dt_s: float, reasons: list[Reason]
    ) -> DataQuality:
        """Contrôle de plausibilité de la pluie (R-12) et mise à jour des cumuls."""
        f = self.cfg.features
        lim = self.cfg.physical_limits
        for s in (node.rain_1h, node.rain_3h, node.rain_24h, node.pulse_window):
            s.expire(m.ts)
        if m.sensor_status.rain is not SensorState.OK:
            return DataQuality(m.sensor_status.rain.value)

        intensity = m.rain_mm_h
        pulses = m.rain_pulses
        quality = DataQuality.OK
        if intensity is not None and not in_range(intensity, lim.rain_mm_h):
            reasons.append(Reason("R-12", f"Intensité {intensity:.2f} mm/h hors plage : écartée"))
            intensity, quality = None, DataQuality.OUTLIER
        if pulses is not None and not in_range(
            float(pulses), (float(lim.rain_pulses[0]), float(lim.rain_pulses[1]))
        ):
            reasons.append(Reason("R-12", f"{pulses} impulsions hors plage : valeur écartée"))
            pulses, quality = None, DataQuality.OUTLIER
        if intensity is None and pulses is None:
            return quality if quality is DataQuality.OUTLIER else DataQuality.NO_DATA

        if pulses is not None:
            increment = pulses * f.rain_mm_per_pulse
            node.pulse_window.add(m.ts, increment)
        else:
            assert intensity is not None
            increment = intensity * min(dt_s, f.max_rain_integration_gap_s) / 3600.0
        if intensity is None:
            intensity = node.pulse_window.total * 3600.0 / f.pulse_intensity_window_s
        for s in (node.rain_1h, node.rain_3h, node.rain_24h):
            s.add(m.ts, increment)
        node.last_intensity = intensity
        node.last_rain_ts = m.ts
        return quality

    def _accept(self, node: NodeState, m: Measurement) -> Decision:
        cfg = self.cfg
        pre: list[Reason] = []

        if is_restart(m, node.last_ts, node.last_seq):
            node.seen_seqs.clear()
            node.seen_order.clear()
            pre.append(Reason("INFO", f"Séquence remise à {m.seq} : redémarrage probable du nœud"))

        dt_s = cfg.sampling_period_s
        if node.last_ts is not None:
            dt_s = (m.ts - node.last_ts).total_seconds()
            if dt_s > cfg.stale_after_s:
                node.hyst.reset_counters()
                pre.append(
                    Reason(
                        "R-11",
                        f"Reprise après {dt_s:.0f} s sans mesure : compteurs de"
                        " confirmation réinitialisés (aucune baisse sur données manquantes)",
                    )
                )

        dq_water = self._process_water(node, m, pre)
        dq_rain = self._process_rain(node, m, dt_s, pre)
        node.prune_water(m.ts)
        node.last_ts = m.ts
        node.last_seq = m.seq
        node.remember_seq(m.seq)

        stale = cfg.stale_after_s
        water_usable = (
            m.sensor_status.water is SensorState.OK
            and bool(node.water_values)
            and (m.ts - node.water_values[-1][0]).total_seconds() <= stale
        )
        rain_usable = (
            m.sensor_status.rain is SensorState.OK
            and node.last_rain_ts is not None
            and (m.ts - node.last_rain_ts).total_seconds() <= stale
        )

        indicators = self._indicators(node, m.ts, water_usable, rain_usable)

        if not water_usable and not rain_usable:
            node.hyst.reset_counters()
            reason = Reason(
                "R-11",
                f"Capteurs inexploitables (eau={dq_water.value}, pluie={dq_rain.value}) :"
                f" niveau {node.level} maintenu, alerte technique",
            )
            return self._hold(
                m.node_id, node, m.ts, m.seq, (*pre, reason), dq_water, dq_rain, indicators
            )

        result = apply_rules(
            RuleInputs(
                h=indicators.water_level_smooth_cm,
                v=indicators.rise_rate_cm_min,
                i=indicators.rain_intensity_mm_h,
                p3=indicators.rain_3h_mm,
            ),
            water_usable=water_usable,
            rain_usable=rain_usable,
            cfg=cfg,
        )

        level3_confirmed = False
        if water_usable:
            st = cfg.stability
            recent = [v for _, v in list(node.water_values)[-st.level3_confirm_window :]]
            hits = sum(1 for v in recent if v >= cfg.thresholds.water_cm[2])
            level3_confirmed = hits >= st.level3_confirm_hits

        hyst = apply_hysteresis(
            node.hyst,
            result.proposed,
            h=indicators.water_level_smooth_cm if water_usable else None,
            ts=m.ts,
            level3_confirmed=level3_confirmed,
            cfg=cfg,
        )
        reasons = (*pre, *result.reasons, *hyst.reasons)
        event = None
        if hyst.changed:
            cause = ", ".join(dict.fromkeys(r.rule for r in (*result.reasons, *hyst.reasons)))
            event = LevelChangeEvent(m.node_id, m.ts, hyst.previous_level, hyst.level, cause)
        status = Status.DEGRADE if result.degraded else Status.NOMINAL
        return Decision(
            node_id=m.node_id,
            seq=m.seq,
            ts=m.ts,
            level=hyst.level,
            status=status,
            level_changed=hyst.changed,
            previous_level=hyst.previous_level,
            reasons=reasons,
            indicators=indicators,
            data_quality_water=dq_water,
            data_quality_rain=dq_rain,
            config_version=cfg.version,
            technical_alert=status is Status.DEGRADE,
            event=event,
        )

    def _indicators(
        self, node: NodeState, ts: datetime, water_usable: bool, rain_usable: bool
    ) -> Indicators:
        f = self.cfg.features
        h = v = None
        if water_usable:
            values = list(node.water_values)
            h = median([x for _, x in values[-f.smoothing_samples :]])
            series = filtered_window(values, ts, f.rise_window_s, f.smoothing_samples)
            if len(series) >= f.rise_min_samples:
                span_min = series[-1][0] - series[0][0]
                if span_min * 60.0 >= f.rise_min_span_s:
                    v = linear_slope(series)
        if not rain_usable:
            return Indicators(water_level_smooth_cm=h, rise_rate_cm_min=v)
        return Indicators(
            water_level_smooth_cm=h,
            rise_rate_cm_min=v,
            rain_intensity_mm_h=node.last_intensity,
            rain_1h_mm=node.rain_1h.total,
            rain_3h_mm=node.rain_3h.total,
            rain_24h_mm=node.rain_24h.total,
        )


def _raw_node_id(raw: Any) -> str:
    if isinstance(raw, dict):
        value = raw.get("node_id")
        if isinstance(value, str) and value.strip():
            return value[:64]
    return UNKNOWN_NODE


def _raw_seq(raw: Any) -> int | None:
    if isinstance(raw, dict):
        value = raw.get("seq")
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def _ts_or_none(raw: Any) -> datetime | None:
    """Horodatage d'une mesure rejouée, utilisé comme « maintenant » (pas de faux futur)."""
    if isinstance(raw, Measurement):
        return raw.ts
    if isinstance(raw, dict):
        try:
            return parse_timestamp(raw.get("ts"))
        except InvalidMeasurement:
            return None
    return None
