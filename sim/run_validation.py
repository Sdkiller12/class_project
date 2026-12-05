"""Rapport de validation automatique (FR-15) : critères AC-01 à AC-09.

Usage ::

    python -m sim.run_validation --out reports [--coverage-json reports/coverage.json] [--check]

Produit ``reports/validation_report.md``, ``reports/metrics.json``, une matrice de confusion
(CSV) et un graphe PNG par scénario. Avec ``--check``, le code de sortie vaut 1 si un
critère n'est pas atteint (utilisé par la CI). TOUTES LES DONNÉES SONT SIMULÉES.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from floodguard_risk import RiskEngine, load_config
from floodguard_risk.config import Config

from .golden import GOLDEN_DIR, check_golden_dir
from .scenarios import D5_DAY, SCENARIOS, Scenario, generate
from .simulate import Record, run_scenario

#: Tolérance de détection (s) : la confirmation et le lissage introduisent un délai
#: borné par AC-03 (1 min). Les pas situés moins de GRACE_S après une montée de la vérité
#: terrain ne sont pas comptés comme manqués dans les rappels « avec tolérance ».
GRACE_S = 60.0
LEVEL_COLORS = ("#2E9E4F", "#E6C200", "#F28C28", "#C62828")  # TRD : vert/jaune/orange/rouge
LABELS = ("Normal", "Vigilance", "Alerte", "Danger")


# --------------------------------------------------------------------------- métriques
def _onsets(truth: Sequence[int], t: Sequence[float], min_level: int) -> list[float]:
    """Instants où la vérité terrain passe à un niveau >= ``min_level`` (début inclus)."""
    out: list[float] = []
    prev = 0  # le moteur démarre au niveau 0
    for lv, ts in zip(truth, t, strict=True):
        if lv >= min_level > prev:
            out.append(ts)
        prev = lv
    return out


def _in_grace(ts: float, onsets: Sequence[float]) -> bool:
    return any(0 <= ts - o < GRACE_S for o in onsets)


def recall(records: Sequence[Record], min_level: int, grace: bool) -> tuple[int, int]:
    """(détectés, total) des pas où vérité >= ``min_level`` (moteur >= ``min_level``)."""
    truth = [r.step.truth for r in records]
    t = [r.step.t_s for r in records]
    onsets = _onsets(truth, t, min_level) if grace else []
    hit = tot = 0
    for r in records:
        if r.step.truth >= min_level and not (grace and _in_grace(r.step.t_s, onsets)):
            tot += 1
            hit += r.level >= min_level
    return hit, tot


def detection_delays(records: Sequence[Record], cfg: Config) -> list[float]:
    """AC-03 : délai entre le franchissement réel du seuil 3 (h vrai) et le niveau 3."""
    t3 = cfg.thresholds.water_cm[2]
    delays: list[float] = []
    prev_h: float | None = None
    for idx, r in enumerate(records):
        h = r.step.h_true
        crossed = h >= t3 and (prev_h is None or prev_h < t3)
        prev_h = h
        if not crossed or not r.step.water_observable:
            continue
        detect = next((x.step.t_s for x in records[idx:] if x.level == 3), None)
        delays.append(float("inf") if detect is None else detect - r.step.t_s)
    return delays


def parasitic_changes(records: Sequence[Record]) -> list[dict[str, Any]]:
    """AC-04 : changements non justifiés par la vérité terrain.

    Une hausse vers L à t est justifiée si la vérité atteint >= L dans [t-300 s, t+60 s] ;
    une baisse vers L est justifiée si la vérité est <= L à t.
    """
    out: list[dict[str, Any]] = []
    for r in records:
        if not r.changed or r.decision is None:
            continue
        t = r.step.t_s
        prev = r.decision.previous_level
        if r.level > prev:
            ok = any(
                x.step.truth >= r.level for x in records if t - 300 <= x.step.t_s <= t + GRACE_S
            )
        else:
            ok = r.step.truth <= r.level
        if not ok:
            out.append({"t_min": round(t / 60, 2), "from": prev, "to": r.level})
    return out


def max_changes_per_minute(records: Sequence[Record]) -> int:
    """Nombre maximal de changements de niveau dans une fenêtre glissante de 60 s."""
    times = [r.step.t_s for r in records if r.changed]
    return max((sum(1 for u in times if t <= u < t + 60) for t in times), default=0)


def gap_violations(records: Sequence[Record], sc: Scenario, cfg: Config) -> dict[str, Any]:
    """AC-05 : pendant un trou (et à la reprise) le niveau n'est jamais abaissé."""
    ts = cfg.sampling_period_s
    checked = violations = insufficient = 0
    for g_start, g_len in sc.gaps:
        k0 = round(g_start * 60 / ts)
        k1 = k0 + round(g_len * 60 / ts)
        before = records[k0 - 1].level
        seen_insufficient = False
        for r in records[k0 : k1 + 1]:  # trou + première mesure après reprise
            checked += 1
            violations += r.level < before
            seen_insufficient |= r.status == "DONNEES_INSUFFISANTES"
        insufficient += seen_insufficient
    return {
        "gaps": len(sc.gaps),
        "steps_checked": checked,
        "violations": violations,
        "gaps_flagged_insufficient": insufficient,
    }


def confusion(all_records: Sequence[Record]) -> list[list[int]]:
    """Matrice de confusion 4x4 (lignes : vérité, colonnes : moteur)."""
    m = [[0] * 4 for _ in range(4)]
    for r in all_records:
        m[r.step.truth][r.level] += 1
    return m


def timing(cfg: Config) -> dict[str, float]:
    """AC-07 : temps d'évaluation d'une mesure (bibliothèque seule), sur 24 h simulées."""
    payloads = [s.payload for s in generate(D5_DAY, cfg) if s.payload is not None]
    engine = RiskEngine(cfg)
    durations: list[float] = []
    for p in payloads:
        t0 = time.perf_counter()
        engine.evaluate(p, now=None)
        durations.append((time.perf_counter() - t0) * 1000.0)
    durations.sort()
    return {
        "n": float(len(durations)),
        "mean_ms": statistics.fmean(durations),
        "p99_ms": durations[int(0.99 * (len(durations) - 1))],
        "max_ms": durations[-1],
    }


# --------------------------------------------------------------------------- graphes
def plot_scenario(sc: Scenario, records: Sequence[Record], cfg: Config, path: Path) -> None:
    """Graphe en 3 panneaux (niveau d'eau, pluie, niveau de risque) d'un scénario."""
    t = [r.step.t_s / 60 for r in records]
    fig, (ax1, ax2, ax3) = plt.subplots(
        3, 1, figsize=(10, 7.2), sharex=True, gridspec_kw={"height_ratios": [2.2, 1.2, 1.6]}
    )
    ink, muted, grid = "#1F2937", "#6B7280", "#E5E7EB"
    for ax in (ax1, ax2, ax3):
        ax.grid(axis="y", color=grid, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.spines["left"].set_color(muted)
        ax.spines["bottom"].set_color(muted)
        ax.tick_params(colors=muted, labelsize=8)

    meas = [
        (r.step.t_s / 60, r.step.payload["water_level_cm"])
        for r in records
        if r.step.payload is not None
        and r.step.payload["water_level_cm"] is not None
        and r.step.payload["sensor_status"]["water"] == "OK"
    ]
    ax1.plot(
        [m[0] for m in meas],
        [m[1] for m in meas],
        ".",
        ms=2.5,
        color="#93A3B8",
        label="mesure simulée (bruitée)",
    )
    ax1.plot(t, [r.step.h_true for r in records], color="#12305F", lw=2, label="niveau réel")
    for lv, thr in enumerate(cfg.thresholds.water_cm, start=1):
        ax1.axhline(thr, color=LEVEL_COLORS[lv], lw=1, ls="--")
        ax1.text(t[-1], thr, f" {LABELS[lv]} {thr:g} cm", va="center", fontsize=7, color=ink)
    ax1.set_ylabel("Niveau d'eau (cm)", fontsize=9, color=ink)
    ax1.legend(loc="upper left", fontsize=8, frameon=False)

    rain = [r.step.i_true for r in records]
    ax2.plot(t, rain, color="#12305F", lw=2)
    ax2.set_ylim(0, max(5.0, max(rain) * 1.15))
    ax2.set_ylabel("Pluie réelle (mm/h)", fontsize=9, color=ink)

    ax3.step(
        t,
        [r.step.truth for r in records],
        where="post",
        color="#9CA3AF",
        lw=4,
        label="vérité terrain",
    )
    ax3.step(t, [r.level for r in records], where="post", color="#12305F", lw=2, label="moteur D4")
    for r in records:
        if r.status in ("DEGRADE", "DONNEES_INSUFFISANTES"):
            ax3.axvspan(
                r.step.t_s / 60,
                r.step.t_s / 60 + cfg.sampling_period_s / 60,
                color="#F3F4F6" if r.status == "DEGRADE" else "#FDE2E2",
                lw=0,
            )
    ax3.set_yticks(range(4), [f"{i} {LABELS[i]}" for i in range(4)], fontsize=8)
    ax3.set_ylim(-0.3, 3.3)
    ax3.set_xlabel("Temps (min)", fontsize=9, color=ink)
    ax3.legend(loc="upper left", fontsize=8, frameon=False, ncol=2)
    ax3.text(
        0.995,
        0.03,
        "zones grisées : DEGRADE / rosées : DONNEES_INSUFFISANTES",
        transform=ax3.transAxes,
        ha="right",
        fontsize=7,
        color=muted,
    )

    fig.suptitle(
        f"{sc.sid} - {sc.name}  [DONNÉES SIMULÉES]", fontsize=11, color=ink, x=0.01, ha="left"
    )
    fig.text(0.01, 0.935, f"Attendu : {sc.expected}", fontsize=8, color=muted)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(path, dpi=110)
    plt.close(fig)


# --------------------------------------------------------------------------- rapport
def _pct(hit: int, tot: int) -> float:
    return 100.0 * hit / tot if tot else 100.0


def run(out: Path, coverage_json: Path | None) -> dict[str, Any]:
    """Calcule toutes les métriques, écrit le rapport et renvoie le dictionnaire de résultats."""
    cfg = load_config()
    out.mkdir(parents=True, exist_ok=True)
    per_scenario: dict[str, Any] = {}
    all_records: list[Record] = []
    delays: list[float] = []
    parasitic: dict[str, Any] = {}
    gaps: dict[str, Any] = {}
    reasons_ok = reasons_tot = 0

    for sc in SCENARIOS:
        recs = run_scenario(sc, cfg)
        all_records.extend(recs)
        plot_scenario(sc, recs, cfg, out / f"{sc.sid}.png")
        d = detection_delays(recs, cfg)
        delays.extend(d)
        par = parasitic_changes(recs)
        if sc.parasitic_check:
            parasitic[sc.sid] = {
                "parasitic": par,
                "max_changes_per_min": max_changes_per_minute(recs),
            }
        if sc.gaps:
            gaps[sc.sid] = gap_violations(recs, sc, cfg)
        for r in recs:
            if r.decision is not None:
                reasons_tot += 1
                reasons_ok += len(r.decision.reasons) >= 1
        h3, n3 = recall(recs, 3, grace=True)
        h2, n2 = recall(recs, 2, grace=True)
        per_scenario[sc.sid] = {
            "name": sc.name,
            "expected": sc.expected,
            "steps": len(recs),
            "max_level": max(r.level for r in recs),
            "max_truth": max(r.step.truth for r in recs),
            "changes": sum(r.changed for r in recs),
            "statuses": sorted({r.status for r in recs}),
            "recall_ge2": f"{h2}/{n2}",
            "recall_3": f"{h3}/{n3}",
            "detection_delays_s": d,
            "unjustified_changes": len(par),
        }

    h3g, n3g = recall(all_records, 3, grace=True)
    h3r, n3r = recall(all_records, 3, grace=False)
    h2g, n2g = recall(all_records, 2, grace=True)
    h2r, n2r = recall(all_records, 2, grace=False)
    cm = confusion(all_records)
    per_level = {LABELS[i]: _pct(cm[i][i], sum(cm[i])) for i in range(4) if sum(cm[i])}
    tim = timing(cfg)
    golden = check_golden_dir(GOLDEN_DIR, cfg)
    coverage = None
    if coverage_json and coverage_json.is_file():
        coverage = json.loads(coverage_json.read_text())["totals"]["percent_covered"]

    max_delay = max(delays) if delays else 0.0
    n_par = sum(len(v["parasitic"]) for v in parasitic.values())
    gap_viol = sum(v["violations"] for v in gaps.values())
    gap_checked = sum(v["steps_checked"] for v in gaps.values())
    ac = {
        "AC-01": {
            "cible": "100 %",
            "mesure": _pct(h3g, n3g),
            "ok": h3g == n3g,
            "detail": f"{h3g}/{n3g} pas (tolérance {GRACE_S:g} s) ; sans tolérance"
            f" {_pct(h3r, n3r):.1f} %",
        },
        "AC-02": {
            "cible": ">= 95 %",
            "mesure": _pct(h2g, n2g),
            "ok": _pct(h2g, n2g) >= 95,
            "detail": f"{h2g}/{n2g} pas (tolérance {GRACE_S:g} s) ; sans tolérance"
            f" {_pct(h2r, n2r):.1f} %",
        },
        "AC-03": {
            "cible": "<= 60 s",
            "mesure": max_delay,
            "ok": max_delay <= 60,
            "detail": f"délais {delays} s",
        },
        "AC-04": {
            "cible": "0",
            "mesure": n_par,
            "ok": n_par == 0,
            "detail": json.dumps(parasitic, ensure_ascii=False),
        },
        "AC-05": {
            "cible": "100 %",
            "mesure": _pct(gap_checked - gap_viol, gap_checked),
            "ok": gap_viol == 0,
            "detail": json.dumps(gaps, ensure_ascii=False),
        },
        "AC-06": {
            "cible": ">= 85 %",
            "mesure": coverage,
            "ok": coverage is not None and coverage >= 85,
            "detail": "pytest --cov (src/floodguard_risk)"
            if coverage is not None
            else "non mesurée : lancer pytest --cov --cov-report=json:reports/coverage.json",
        },
        "AC-07": {
            "cible": "< 10 ms",
            "mesure": tim["mean_ms"],
            "ok": tim["p99_ms"] < 10,
            "detail": f"moyenne {tim['mean_ms']:.3f} ms, p99 {tim['p99_ms']:.3f} ms,"
            f" max {tim['max_ms']:.3f} ms sur {int(tim['n'])} mesures",
        },
        "AC-08": {
            "cible": "100 %",
            "mesure": _pct(reasons_ok, reasons_tot),
            "ok": reasons_ok == reasons_tot,
            "detail": f"{reasons_ok}/{reasons_tot}",
        },
        "AC-09": {
            "cible": "100 %",
            "mesure": _pct(golden["match"], golden["total"]),
            "ok": golden["match"] == golden["total"] and golden["total"] > 0,
            "detail": f"{golden['match']}/{golden['total']} pas sur {golden['files']}"
            " golden files (implémentation Python de référence)",
        },
    }
    results = {
        "simulated_data": True,
        "config_version": cfg.version,
        "grace_s": GRACE_S,
        "acceptance": ac,
        "confusion_matrix": cm,
        "recall_per_level_pct": per_level,
        "scenarios": per_scenario,
    }
    (out / "metrics.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    with (out / "confusion_matrix.csv").open("w", encoding="utf-8") as fh:
        fh.write("verite\\moteur," + ",".join(LABELS) + "\n")
        for i in range(4):
            fh.write(LABELS[i] + "," + ",".join(str(x) for x in cm[i]) + "\n")
    (out / "validation_report.md").write_text(_markdown(results), encoding="utf-8")
    return results


def _fmt_measure(v: Any) -> str:
    if v is None:
        return "n/d"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def _markdown(res: dict[str, Any]) -> str:
    lines = [
        "# Rapport de validation D4 - moteur de règles v0",
        "",
        "> **DONNÉES SIMULÉES.** Seuils provisoires (hypothèses), configuration"
        f" `{res['config_version']}`. Généré par `python -m sim.run_validation`.",
        "",
        "## Critères d'acceptation",
        "",
        "| Critère | Cible | Mesuré | Résultat | Détail |",
        "|---|---|---|---|---|",
    ]
    for k, v in res["acceptance"].items():
        detail = str(v["detail"]).replace("|", "/")
        if len(detail) > 160:
            detail = detail[:157] + "..."
        lines.append(
            f"| {k} | {v['cible']} | {_fmt_measure(v['mesure'])} |"
            f" {'OK' if v['ok'] else 'ÉCHEC'} | {detail} |"
        )
    lines += [
        "",
        f"Tolérance de détection : {res['grace_s']:g} s après chaque montée de la vérité"
        " terrain (délai de confirmation borné par AC-03). Les valeurs sans tolérance sont"
        " données dans la colonne Détail.",
        "",
        "## Matrice de confusion (tous scénarios, pas de 10 s)",
        "",
        "| Vérité \\ Moteur | " + " | ".join(LABELS) + " | Rappel |",
        "|---|---|---|---|---|---|",
    ]
    cm = res["confusion_matrix"]
    for i in range(4):
        tot = sum(cm[i])
        rec = f"{100 * cm[i][i] / tot:.1f} %" if tot else "n/d"
        lines.append(f"| {LABELS[i]} | " + " | ".join(str(x) for x in cm[i]) + f" | {rec} |")
    lines += [
        "",
        "Les erreurs hors diagonale au-dessus de la diagonale sont des sur-estimations"
        " (hystérésis de décrue : choix de sûreté NFR-04) ; celles en dessous sont les"
        " retards de confirmation.",
        "",
        "## Scénarios",
        "",
        "| ID | Scénario | Attendu | Niv. max (moteur/vérité) | Changements |"
        " Statuts | Rappel >=2 | Rappel 3 | Changements injustifiés | Graphe |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for sid, s in res["scenarios"].items():
        lines.append(
            f"| {sid} | {s['name']} | {s['expected']} | {s['max_level']}/{s['max_truth']} |"
            f" {s['changes']} | {', '.join(s['statuses'])} | {s['recall_ge2']} |"
            f" {s['recall_3']} | {s['unjustified_changes']} | [PNG]({sid}.png) |"
        )
    lines += [
        "",
        "## Limites",
        "",
        "- La vérité terrain applique la définition des niveaux aux signaux réels non bruités :"
        " le rapport valide la robustesse dynamique (bruit, pannes, trous, confirmation,"
        " hystérésis), pas la pertinence des seuils, qui exige des mesures réelles (banc D7).",
        "- AC-09 ne porte aujourd'hui que sur l'implémentation Python ; la parité ESP32/C++"
        " sera vérifiée avec les mêmes golden files quand le portage existera.",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Point d'entrée en ligne de commande."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("reports"))
    parser.add_argument("--coverage-json", type=Path, default=None)
    parser.add_argument("--check", action="store_true", help="code 1 si un critère échoue")
    args = parser.parse_args(argv)
    cov = args.coverage_json or (args.out / "coverage.json")
    res = run(args.out, cov)
    failed = []
    for k, v in res["acceptance"].items():
        print(
            f"{k}: {'OK   ' if v['ok'] else 'ECHEC'} mesure={_fmt_measure(v['mesure'])}"
            f" cible={v['cible']}"
        )
        if not v["ok"] and not (k == "AC-06" and v["mesure"] is None):
            failed.append(k)
    print(f"Rapport : {args.out / 'validation_report.md'}")
    return 1 if (args.check and failed) else 0


if __name__ == "__main__":
    sys.exit(main())
