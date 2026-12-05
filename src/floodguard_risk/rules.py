"""Règles de classification R-01 à R-10 (TRD §6.3).

:func:`apply_rules` est une fonction **pure** : à indicateurs et configuration identiques,
elle renvoie le même niveau proposé et les mêmes raisons (NFR-01). Elle ne gère ni la
confirmation, ni l'hystérésis (voir :mod:`hysteresis`), ni R-11 / R-12 (voir :mod:`engine`).
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import Config
from .features import level_from
from .models import Reason, RiskLevel

LEVEL_NAMES = {1: "vigilance", 2: "alerte", 3: "danger"}


@dataclass(frozen=True)
class RuleInputs:
    """Indicateurs utilisés par les règles (``None`` = non disponible)."""

    h: float | None
    v: float | None
    i: float | None
    p3: float | None


@dataclass(frozen=True)
class Partials:
    """Niveaux partiels N_h, N_I, N_P, N_v."""

    n_h: int
    n_i: int
    n_p: int
    n_v: int


@dataclass(frozen=True)
class RulesResult:
    """Résultat des règles : niveau proposé (avant hystérésis), raisons et niveaux partiels."""

    proposed: int
    reasons: tuple[Reason, ...]
    partials: Partials
    degraded: bool


def _fmt(x: float) -> str:
    return f"{x:.2f}"


def _thr_text(value: float, n: int, thresholds: tuple[float, float, float], unit: str) -> str:
    """Texte « valeur >= seuil <nom> » ou « valeur < seuil vigilance »."""
    if n == 0:
        return f"{_fmt(value)} {unit} < seuil vigilance {thresholds[0]:g} {unit}"
    return f"{_fmt(value)} {unit} >= seuil {LEVEL_NAMES[n]} {thresholds[n - 1]:g} {unit}"


def apply_rules(
    f: RuleInputs, *, water_usable: bool, rain_usable: bool, cfg: Config
) -> RulesResult:
    """Applique R-01 à R-10 et renvoie le niveau proposé avec ses raisons.

    ``water_usable`` / ``rain_usable`` indiquent si les données du capteur sont exploitables
    (état OK et valeur récente). Les deux à ``False`` relèvent de R-11 (géré par le moteur) ;
    dans ce cas la fonction renvoie un niveau 0 et ne doit pas être utilisée seule.
    """
    th = cfg.thresholds
    reasons: list[Reason] = []
    # Un capteur déclaré exploitable sans valeur est traité comme inexploitable.
    water_usable = water_usable and f.h is not None
    rain_usable = rain_usable and (f.i is not None or f.p3 is not None)

    h = f.h if water_usable else None
    v = f.v if water_usable else None
    i = f.i if rain_usable else None
    p3 = f.p3 if rain_usable else None

    n_h = level_from(h, th.water_cm)
    n_v = level_from(v, th.rise_cm_min)
    n_i = level_from(i, th.rain_mm_h)
    n_p = level_from(p3, th.rain_3h_mm)
    partials = Partials(n_h=n_h, n_i=n_i, n_p=n_p, n_v=n_v)

    # R-01 / R-03 : le niveau d'eau est la référence principale.
    level = n_h
    if h is not None:
        reasons.append(
            Reason("R-01", f"Niveau de base N_h={n_h} (niveau d'eau, référence principale)")
        )
        reasons.append(Reason("R-03", "Niveau d'eau h=" + _thr_text(h, n_h, th.water_cm, "cm")))

    # R-02 : le cumul de pluie relève le niveau d'un cran au plus.
    if p3 is not None and n_p >= 2:
        target = 2 if n_p == 3 else 1
        before = level
        level = max(level, target)
        effect = f"niveau relevé {before}->{level}" if level > before else "sans effet"
        reasons.append(
            Reason("R-02", f"Cumul 3 h P3={_thr_text(p3, n_p, th.rain_3h_mm, 'mm')} ({effect})")
        )

    # R-04 : pluie intense seule.
    if i is not None and n_i >= 2:
        before = level
        level = max(level, 1)
        effect = f"niveau relevé {before}->{level}" if level > before else "sans effet"
        reasons.append(
            Reason("R-04", f"Intensité I={_thr_text(i, n_i, th.rain_mm_h, 'mm/h')} ({effect})")
        )

    # R-05 : montée rapide => escalade d'un cran (si déjà au moins vigilance).
    if v is not None and n_v >= 2 and level >= 1:
        before = level
        level = min(level + 1, int(RiskLevel.DANGER))
        reasons.append(
            Reason(
                "R-05",
                f"Montée rapide v={_thr_text(v, n_v, th.rise_cm_min, 'cm/min')} :"
                f" escalade {before}->{level}",
            )
        )

    # R-06 : pluie forte ET montée rapide => au moins alerte.
    if i is not None and v is not None and n_i >= 2 and n_v >= 2:
        before = level
        level = max(level, 2)
        effect = f"niveau relevé {before}->{level}" if level > before else "sans effet"
        reasons.append(
            Reason(
                "R-06",
                f"Pluie forte I={_fmt(i)} mm/h et montée v={_fmt(v)} cm/min ({effect})",
            )
        )

    # R-07 : jamais en dessous de la mesure directe.
    if level < n_h:  # pragma: no cover - impossible avec les règles ci-dessus (garde-fou)
        reasons.append(Reason("R-07", f"Niveau ramené à N_h={n_h} (la mesure directe prime)"))
        level = n_h

    degraded = False
    # R-09 : capteur de niveau inexploitable => pluie seule, plafonné.
    if not water_usable and rain_usable:
        degraded = True
        cap = cfg.degraded.max_level_without_water_sensor
        if level > cap:  # pragma: no cover - inatteignable avec R-02/R-04 (garde-fou)
            level = cap
        i_txt = "n/d" if i is None else f"{_fmt(i)} mm/h"
        p_txt = "n/d" if p3 is None else f"{_fmt(p3)} mm"
        reasons.append(
            Reason(
                "R-09",
                f"Capteur de niveau inexploitable : niveau calculé sur la pluie seule"
                f" (I={i_txt}, P3={p_txt}), plafonné à {cap}",
            )
        )

    # R-10 : capteur de pluie inexploitable => h et v seuls.
    if water_usable and not rain_usable:
        degraded = True
        reasons.append(
            Reason("R-10", "Capteur de pluie inexploitable : niveau calculé sur h et v seuls")
        )

    # Garde-fou : sans aucune donnée exploitable, le moteur applique R-11 (niveau maintenu).
    if not water_usable and not rain_usable:
        reasons.append(Reason("R-11", "Aucune donnée exploitable : niveau non calculable"))

    return RulesResult(proposed=level, reasons=tuple(reasons), partials=partials, degraded=degraded)
