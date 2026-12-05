"""Simulateur de séries temporelles et les 12 scénarios de référence (TRD §8).

TOUTES LES DONNÉES PRODUITES ICI SONT SIMULÉES : aucune ne provient d'un capteur réel.

Chaque scénario est reproductible (graine) et produit, à chaque pas ``Ts`` :

* la mesure envoyée au moteur (contrat d'entrée), avec bruit gaussien et défauts injectés
  (pics, panne de capteur, valeur figée, trous de données) ;
* la **vérité terrain** : le niveau attendu, obtenu en appliquant la définition des niveaux
  (table des seuils et règles validées) aux signaux réels NON bruités et SANS délai de
  confirmation. Le moteur, lui, ne voit que des mesures bruitées et défaillantes.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from floodguard_risk.config import Config

SIM_START = datetime(2026, 11, 2, 6, 0, 0, tzinfo=UTC)
SIM_NODE = "FG-SIM-01"

Profile = Callable[[float], float]  # t (minutes) -> valeur


def piecewise(points: Sequence[tuple[float, float]]) -> Profile:
    """Profil linéaire par morceaux défini par des points (t en minutes, valeur)."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]

    def f(t: float) -> float:
        return float(np.interp(t, xs, ys))

    return f


@dataclass(frozen=True)
class Fault:
    """Défaut injecté sur un capteur entre ``start_min`` et ``end_min``.

    ``mode`` : ``FAULT`` (état déclaré FAULT, valeur figée), ``ABSENT`` (pas de valeur).
    """

    sensor: str  # "water" ou "rain"
    start_min: float
    end_min: float
    mode: str = "FAULT"

    def active(self, t_min: float) -> bool:
        """Indique si le défaut est actif à l'instant ``t_min``."""
        return self.start_min <= t_min < self.end_min


@dataclass(frozen=True)
class Scenario:
    """Description d'un scénario de simulation."""

    sid: str
    name: str
    expected: str
    duration_min: float
    water: Profile
    rain: Profile
    seed: int
    water_noise_cm: float = 0.3
    rain_noise_rel: float = 0.08
    rain_mode: str = "intensity"  # "intensity" ou "pulses"
    spikes: tuple[tuple[float, float], ...] = ()  # (t en min, écart en cm)
    faults: tuple[Fault, ...] = ()
    gaps: tuple[tuple[float, float], ...] = ()  # (début en min, durée en min)
    parasitic_check: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class Step:
    """Un pas de simulation : mesure (ou trou) et vérité terrain."""

    t_s: float
    ts: datetime
    payload: dict[str, Any] | None  # None = trou de données
    h_true: float
    v_true: float
    i_true: float
    p3_true: float
    water_observable: bool
    rain_observable: bool
    truth: int


def expert_level(
    *,
    h: float,
    v: float,
    i: float,
    p3: float,
    water_observable: bool,
    rain_observable: bool,
    cfg: Config,
) -> int:
    """Niveau attendu (vérité terrain) à partir des signaux réels.

    Implémentation indépendante de ``floodguard_risk.rules`` : elle encode la définition
    des niveaux validée par D4 (TRD §6.3) sans hystérésis ni confirmation. Si un capteur
    est en panne, l'expert ne peut juger qu'avec l'information disponible (R-09 / R-10).
    """
    th = cfg.thresholds

    def lv(x: float, t: tuple[float, float, float]) -> int:
        return (x >= t[0]) + (x >= t[1]) + (x >= t[2])

    n_h = lv(h, th.water_cm) if water_observable else 0
    n_v = lv(v, th.rise_cm_min) if water_observable else 0
    n_i = lv(i, th.rain_mm_h) if rain_observable else 0
    n_p = lv(p3, th.rain_3h_mm) if rain_observable else 0
    level = n_h
    if n_p == 3:
        level = max(level, 2)
    elif n_p == 2:
        level = max(level, 1)
    if n_i >= 2:
        level = max(level, 1)
    if n_v >= 2 and level >= 1:
        level = min(level + 1, 3)
    if n_i >= 2 and n_v >= 2:
        level = max(level, 2)
    if not water_observable:
        level = min(level, cfg.degraded.max_level_without_water_sensor)
    return level


def generate(sc: Scenario, cfg: Config, start: datetime = SIM_START) -> list[Step]:
    """Génère la série d'un scénario (reproductible grâce à ``sc.seed``)."""
    rng = np.random.default_rng(sc.seed)
    ts_s = cfg.sampling_period_s
    n = round(sc.duration_min * 60 / ts_s) + 1
    t_min = np.arange(n) * ts_s / 60.0

    h_true = np.array([sc.water(t) for t in t_min])
    i_true = np.array([max(0.0, sc.rain(t)) for t in t_min])

    # Cumul réel (mm) puis P3 réel sur 3 h glissantes.
    cum = np.concatenate([[0.0], np.cumsum(i_true[1:] * ts_s / 3600.0)])
    lag3 = round(3 * 3600 / ts_s)
    p3_true = cum - np.concatenate([np.zeros(min(lag3, n)), cum[: max(0, n - lag3)]])

    # Vitesse réelle : pente des moindres carrés sur 5 min (même définition que FR-03),
    # le signal étant supposé constant avant le début du scénario.
    w = round(cfg.features.rise_window_s / ts_s)
    padded = np.concatenate([np.full(w, h_true[0]), h_true])
    x = np.arange(w + 1) * ts_s / 60.0
    xc = x - x.mean()
    sxx = float((xc**2).sum())
    v_true = np.array([float((xc * padded[k : k + w + 1]).sum()) / sxx for k in range(n)])

    spikes = {round(t * 60 / ts_s): d for t, d in sc.spikes}
    gap_idx: set[int] = set()
    for g_start, g_len in sc.gaps:
        k0 = round(g_start * 60 / ts_s)
        gap_idx.update(range(k0, k0 + round(g_len * 60 / ts_s)))

    steps: list[Step] = []
    last_water_sent: float | None = None
    pulses_sent = 0
    mm_per_pulse = cfg.features.rain_mm_per_pulse
    for k in range(n):
        tm = float(t_min[k])
        ts = start + timedelta(seconds=k * ts_s)
        water_fault = next((f for f in sc.faults if f.sensor == "water" and f.active(tm)), None)
        rain_fault = next((f for f in sc.faults if f.sensor == "rain" and f.active(tm)), None)

        noise_w = float(rng.normal(0.0, sc.water_noise_cm))
        noise_r = float(rng.normal(0.0, sc.rain_noise_rel))
        h_meas = round(float(h_true[k]) + noise_w + spikes.get(k, 0.0), 2)

        payload: dict[str, Any] | None = None
        if k not in gap_idx:
            status_w = "OK"
            water_value: float | None = h_meas
            if water_fault is not None:
                status_w = water_fault.mode
                water_value = last_water_sent if water_fault.mode == "FAULT" else None
            else:
                last_water_sent = h_meas
            payload = {
                "node_id": SIM_NODE,
                "seq": 1000 + k,
                "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "water_level_cm": water_value,
                "sensor_status": {"water": status_w, "rain": "OK"},
                "battery_v": round(3.95 - 0.00001 * k, 3),
                "simulated": True,
            }
            if rain_fault is not None:
                payload["sensor_status"]["rain"] = rain_fault.mode
            elif sc.rain_mode == "pulses":
                total_pulses = math.floor(cum[k] / mm_per_pulse + 1e-9)
                payload["rain_pulses"] = total_pulses - pulses_sent
                pulses_sent = total_pulses
            else:
                i_meas = float(i_true[k]) * (1.0 + noise_r) if i_true[k] > 0 else 0.0
                payload["rain_mm_h"] = round(max(0.0, i_meas), 2)

        water_obs = water_fault is None
        rain_obs = rain_fault is None
        truth = expert_level(
            h=float(h_true[k]),
            v=float(v_true[k]),
            i=float(i_true[k]),
            p3=float(p3_true[k]),
            water_observable=water_obs,
            rain_observable=rain_obs,
            cfg=cfg,
        )
        steps.append(
            Step(
                t_s=k * ts_s,
                ts=ts,
                payload=payload,
                h_true=float(h_true[k]),
                v_true=float(v_true[k]),
                i_true=float(i_true[k]),
                p3_true=float(p3_true[k]),
                water_observable=water_obs,
                rain_observable=rain_obs,
                truth=truth,
            )
        )
    return steps


def _s09_water(t: float) -> float:
    if t < 10:
        return 12.0
    if t < 20:
        return 12.0 + 0.3 * (t - 10)  # montée lente (0,3 cm/min) jusqu'à 15 cm
    return 15.0 + 0.8 * math.sin(2 * math.pi * (t - 20) / 4.0)


def _const(value: float) -> Profile:
    return lambda _t: value


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "S01",
        "Temps normal",
        "Niveau 0 pendant toute la durée",
        60,
        _const(3.0),
        _const(0.0),
        seed=101,
    ),
    Scenario(
        "S02",
        "Pluie faible prolongée",
        "Niveau 0 ou 1, aucune alerte",
        180,
        piecewise([(0, 3), (180, 5)]),
        _const(3.0),
        seed=102,
        rain_mode="pulses",
    ),
    Scenario(
        "S03",
        "Averse brève intense, sans montée",
        "Niveau 1 maximum, retour à 0",
        90,
        piecewise([(0, 4), (20, 4), (40, 5), (90, 5)]),
        piecewise([(0, 0), (19.99, 0), (20, 45), (35, 45), (35.01, 0), (90, 0)]),
        seed=103,
    ),
    Scenario(
        "S04",
        "Montée lente progressive",
        "Passage 0, 1, 2 avec délai raisonnable",
        180,
        piecewise([(0, 3), (10, 3), (160, 18), (180, 18)]),
        _const(8.0),
        seed=104,
    ),
    Scenario(
        "S05",
        "Montée rapide avec forte pluie",
        "Niveau 3 atteint, détection <= 1 min",
        90,
        piecewise([(0, 4), (15, 4), (37, 26), (57, 26), (90, 16)]),
        piecewise([(0, 2), (10, 2), (15, 50), (57, 50), (65, 5), (90, 0)]),
        seed=105,
    ),
    Scenario(
        "S06",
        "Bruit et pics isolés du capteur",
        "Aucun changement dû aux pics",
        60,
        _const(10.0),
        _const(0.0),
        seed=106,
        water_noise_cm=0.5,
        spikes=((5, 20), (12, 8), (18, -9), (25, 16), (31, 12), (40, -20), (47, 6), (53, 18)),
        parasitic_check=True,
    ),
    Scenario(
        "S07",
        "Panne du capteur de niveau",
        "Statut dégradé, niveau plafonné à 2 (R-09)",
        120,
        piecewise([(0, 5), (120, 12)]),
        piecewise([(0, 0), (10, 0), (20, 80), (100, 80), (105, 0), (120, 0)]),
        seed=107,
        faults=(Fault("water", 5, 1e9, "FAULT"),),
    ),
    Scenario(
        "S08",
        "Panne du capteur de pluie",
        "Statut dégradé, niveau fondé sur h et v",
        120,
        piecewise([(0, 4), (10, 4), (42, 20), (120, 20)]),
        piecewise([(0, 5), (15, 25), (120, 25)]),
        seed=108,
        faults=(Fault("rain", 15, 1e9, "FAULT"),),
    ),
    Scenario(
        "S09",
        "Oscillation autour d'un seuil",
        "<= 1 changement/min, pas de clignotement",
        60,
        _s09_water,
        _const(1.0),
        seed=109,
        parasitic_check=True,
    ),
    Scenario(
        "S10",
        "Décrue progressive",
        "Descente cran par cran, avec hystérésis",
        150,
        piecewise([(0, 25), (10, 25), (150, 4)]),
        _const(0.0),
        seed=110,
    ),
    Scenario(
        "S11",
        "Perte de données (trous de 1 à 5 min)",
        "Niveau maintenu, DONNEES_INSUFFISANTES, jamais abaissé",
        120,
        piecewise([(0, 17), (30, 17), (120, 6)]),
        _const(2.0),
        seed=111,
        gaps=((12, 1), (25, 2), (45, 3), (70, 4), (95, 5)),
    ),
    Scenario(
        "S12",
        "Montée sans pluie locale (crue amont)",
        "Niveau déterminé par h et v seuls",
        120,
        piecewise([(0, 4), (10, 4), (33, 24.7), (48, 24.7), (120, 10.3)]),
        _const(0.0),
        seed=112,
    ),
)

#: Journée simulée de 24 h pour D5 (matin calme, orage l'après-midi, panne, trou, décrue).
D5_DAY = Scenario(
    "D5-24H",
    "Journée simulée pour D5",
    "Toutes les situations sur 24 h",
    24 * 60,
    piecewise(
        [
            (0, 3),
            (600, 3.5),
            (780, 6),
            (840, 12),
            (870, 24),
            (930, 25),
            (1100, 9),
            (1300, 5),
            (1440, 4),
        ]
    ),
    piecewise(
        [
            (0, 0),
            (540, 0),
            (560, 3),
            (700, 4),
            (760, 20),
            (800, 55),
            (900, 40),
            (960, 5),
            (1000, 0),
            (1440, 0),
        ]
    ),
    seed=2026,
    faults=(Fault("rain", 1150, 1180, "FAULT"), Fault("water", 1300, 1310, "FAULT")),
    gaps=((1200, 4),),
    spikes=((300, 18), (1000, 9)),
)


def get_scenario(sid: str) -> Scenario:
    """Renvoie le scénario d'identifiant ``sid`` (S01..S12 ou D5-24H)."""
    for sc in (*SCENARIOS, D5_DAY):
        if sc.sid == sid:
            return sc
    raise KeyError(sid)
