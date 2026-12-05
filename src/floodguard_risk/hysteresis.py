"""Confirmation, hystérésis et anti-oscillation (FR-05, FR-06, TRD §6.5).

* **Hausse** (H-01) : le niveau proposé doit dépasser le niveau courant sur ``k_up``
  mesures consécutives ; le nouveau niveau est le minimum des propositions de la série.
  Exception R-08 : passage immédiat à 3 si ``h >= seuil 3`` sur 2 des 3 dernières mesures.
* **Baisse** (H-02) : un cran à la fois, seulement si ``h`` reste sous
  ``seuil(niveau courant) x (1 - delta)`` pendant ``k_down`` mesures consécutives **et**
  au moins ``T_down`` minutes. Jamais de baisse sans mesure valide du niveau d'eau (C2).
* **Anti-oscillation** (H-03) : au plus un changement par ``min_change_interval_s``,
  sauf montée vers 3.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .config import Config
from .models import Reason, RiskLevel

DANGER = int(RiskLevel.DANGER)


@dataclass
class HysteresisState:
    """État de confirmation d'un nœud."""

    level: int = 0
    last_change_ts: datetime | None = None
    up_streak: list[int] = field(default_factory=list)
    down_count: int = 0
    down_since: datetime | None = None

    def reset_counters(self) -> None:
        """Réinitialise les compteurs de hausse et de baisse (série interrompue)."""
        self.up_streak.clear()
        self.reset_down()

    def reset_down(self) -> None:
        """Réinitialise le compteur de baisse."""
        self.down_count = 0
        self.down_since = None


@dataclass(frozen=True)
class HysteresisResult:
    """Niveau final après hystérésis, indicateur de changement et raisons."""

    level: int
    changed: bool
    previous_level: int
    reasons: tuple[Reason, ...]


def _anti_osc_ok(state: HysteresisState, ts: datetime, cfg: Config) -> tuple[bool, float]:
    if state.last_change_ts is None:
        return True, float("inf")
    elapsed = (ts - state.last_change_ts).total_seconds()
    return elapsed >= cfg.stability.min_change_interval_s, elapsed


def apply_hysteresis(
    state: HysteresisState,
    proposed: int,
    *,
    h: float | None,
    ts: datetime,
    level3_confirmed: bool,
    cfg: Config,
) -> HysteresisResult:
    """Applique confirmation / hystérésis / anti-oscillation et met à jour ``state``.

    ``h`` vaut ``None`` si le niveau d'eau n'est pas exploitable : la baisse est alors
    bloquée. ``level3_confirmed`` indique que la condition R-08 est remplie.
    """
    st = cfg.stability
    current = state.level
    reasons: list[Reason] = []
    new_level = current

    if proposed > current:
        state.reset_down()
        state.up_streak.append(proposed)
        k_up = st.confirm_up_samples
        if proposed == DANGER and level3_confirmed:
            new_level = DANGER
            reasons.append(
                Reason(
                    "R-08",
                    f"Niveau 3 confirmé : h >= {cfg.thresholds.water_cm[2]:g} cm sur"
                    f" {st.level3_confirm_hits} des {st.level3_confirm_window} dernières"
                    " mesures (passage immédiat)",
                )
            )
        elif len(state.up_streak) >= k_up:
            target = min(state.up_streak[-k_up:])
            ok, elapsed = _anti_osc_ok(state, ts, cfg)
            if target == DANGER or ok:
                new_level = target
                reasons.append(
                    Reason("H-01", f"Hausse {current}->{target} confirmée sur {k_up} mesures")
                )
            else:
                reasons.append(
                    Reason(
                        "H-03",
                        f"Hausse vers {target} différée : dernier changement il y a"
                        f" {elapsed:.0f} s (< {st.min_change_interval_s:g} s)",
                    )
                )
        else:
            reasons.append(
                Reason(
                    "H-01",
                    f"Hausse vers {proposed} en attente de confirmation"
                    f" ({len(state.up_streak)}/{k_up})",
                )
            )
    elif proposed < current:
        state.up_streak.clear()
        if h is None:
            state.reset_down()
            reasons.append(
                Reason(
                    "H-02",
                    f"Baisse bloquée : niveau d'eau non mesuré, niveau {current} maintenu (C2)",
                )
            )
        else:
            limit = cfg.thresholds.water_cm[current - 1] * (1.0 - st.hysteresis_pct / 100.0)
            if h < limit:
                if state.down_since is None:
                    state.down_since = ts
                state.down_count += 1
                held_s = (ts - state.down_since).total_seconds()
                need_s = st.min_hold_down_min * 60.0
                if state.down_count >= st.confirm_down_samples and held_s >= need_s:
                    ok, elapsed = _anti_osc_ok(state, ts, cfg)
                    if ok:
                        new_level = current - 1
                        reasons.append(
                            Reason(
                                "H-02",
                                f"Baisse d'un cran {current}->{new_level} : h={h:.2f} cm <"
                                f" {limit:.2f} cm depuis {state.down_count} mesures"
                                f" ({held_s / 60:.1f} min)",
                            )
                        )
                    else:  # pragma: no cover - la durée de maintien couvre déjà 1 min
                        reasons.append(
                            Reason("H-03", f"Baisse différée (anti-oscillation, {elapsed:.0f} s)")
                        )
                else:
                    reasons.append(
                        Reason(
                            "H-02",
                            f"Baisse vers {proposed} en attente : h={h:.2f} cm < {limit:.2f} cm"
                            f" ({state.down_count}/{st.confirm_down_samples} mesures,"
                            f" {held_s / 60:.1f}/{st.min_hold_down_min:g} min)",
                        )
                    )
            else:
                state.reset_down()
                reasons.append(
                    Reason(
                        "H-02",
                        f"Baisse vers {proposed} bloquée : h={h:.2f} cm >= {limit:.2f} cm"
                        f" (seuil {current} moins marge {st.hysteresis_pct:g} %)",
                    )
                )
    else:
        state.reset_counters()

    changed = new_level != current
    if changed:
        state.level = new_level
        state.last_change_ts = ts
        state.reset_counters()
    return HysteresisResult(
        level=new_level, changed=changed, previous_level=current, reasons=tuple(reasons)
    )
