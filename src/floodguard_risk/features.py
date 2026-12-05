"""Indicateurs dérivés (FR-03) : h, v, I, P1, P3, P24.

* ``h`` : médiane des 3 dernières valeurs valides du niveau d'eau.
* ``v`` : pente (cm/min) d'une régression linéaire sur 5 min. La régression porte sur la
  série filtrée par médiane glissante de 3 points, ce qui neutralise les pics isolés
  (décision D-009).
* ``I`` : ``rain_mm_h`` si fourni, sinon intensité dérivée des impulsions d'auget.
* ``P1, P3, P24`` : cumuls glissants de pluie.

Tout est écrit sans numpy (tampons circulaires et sommes glissantes) pour faciliter
un portage en C++ (NFR-06).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

#: Arrondi appliqué aux indicateurs avant comparaison aux seuils : rend la décision
#: insensible aux erreurs d'arrondi flottant (parité Python / C++, NFR-01).
COMPARE_DECIMALS = 6


def median(values: Sequence[float]) -> float:
    """Médiane d'une séquence non vide."""
    if not values:
        raise ValueError("médiane d'une séquence vide")
    s = sorted(values)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else (s[mid - 1] + s[mid]) / 2.0


def linear_slope(points: Sequence[tuple[float, float]]) -> float | None:
    """Pente des moindres carrés de ``points`` = [(x, y), ...] ; ``None`` si indéfinie."""
    n = len(points)
    if n < 2:
        return None
    mean_x = sum(p[0] for p in points) / n
    mean_y = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mean_x) ** 2 for p in points)
    if sxx <= 0.0:
        return None
    sxy = sum((p[0] - mean_x) * (p[1] - mean_y) for p in points)
    return sxy / sxx


def level_from(value: float | None, thresholds: Sequence[float]) -> int:
    """Niveau partiel 0..3 : nombre de seuils atteints (``value >= seuil``)."""
    if value is None:
        return 0
    v = round(value, COMPARE_DECIMALS)
    return sum(1 for s in thresholds if v >= s)


@dataclass
class RollingSum:
    """Somme glissante sur une fenêtre temporelle (tampon circulaire)."""

    window_s: float
    _items: deque[tuple[datetime, float]] = field(default_factory=deque)
    _total: float = 0.0

    def add(self, ts: datetime, value: float) -> None:
        """Ajoute une contribution datée puis retire les contributions expirées."""
        self._items.append((ts, value))
        self._total += value
        self.expire(ts)

    def expire(self, now: datetime) -> None:
        """Retire les contributions plus anciennes que la fenêtre."""
        while self._items and (now - self._items[0][0]).total_seconds() >= self.window_s:
            _, old = self._items.popleft()
            self._total -= old
        if not self._items:
            self._total = 0.0

    @property
    def total(self) -> float:
        """Somme courante (jamais négative)."""
        return max(0.0, self._total)

    def __len__(self) -> int:
        return len(self._items)


def filtered_window(
    values: Sequence[tuple[datetime, float]], now: datetime, window_s: float, k: int
) -> list[tuple[float, float]]:
    """Points (t en minutes, médiane glissante causale de ``k`` valeurs) de la fenêtre.

    Seuls les points d'âge ``<= window_s`` sont retenus, mais la médiane de chacun utilise
    aussi les valeurs qui le précèdent (même hors fenêtre), pour ne pas fausser la pente.
    """
    out: list[tuple[float, float]] = []
    t0: datetime | None = None
    for i, (ts, _) in enumerate(values):
        if (now - ts).total_seconds() > window_s:
            continue
        if t0 is None:
            t0 = ts
        chunk = [v for _, v in values[max(0, i - k + 1) : i + 1]]
        out.append(((ts - t0).total_seconds() / 60.0, median(chunk)))
    return out
