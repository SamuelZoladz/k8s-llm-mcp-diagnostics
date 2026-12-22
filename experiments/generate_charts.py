"""Generate vector PDF charts from trials_registry.csv."""
import argparse
import csv
import os
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import numpy as np


def fmt_pl(val: float, decimals: int = 2) -> str:
    """Format a float using ROUND_HALF_UP and a Polish decimal comma."""
    q = Decimal(10) ** (-decimals)
    d = Decimal(str(val)).quantize(q, rounding=ROUND_HALF_UP)
    return f"{d:.{decimals}f}".replace(".", ",")

BASE_DIR = Path(__file__).resolve().parent
CSV_PATH = Path(os.environ.get("CSV_PATH", BASE_DIR / "trials_registry.csv"))
OUT_DIR = Path(os.environ.get("CHARTS_OUT_DIR", BASE_DIR / "charts"))

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.5,
    "axes.titlesize": 10.5,
    "axes.labelsize": 9.5,
    "axes.grid": True,
    "grid.alpha": 0.3,
    "axes.spines.top": False,
    "axes.spines.right": False,
})

COLORS = {
    "sam_opis": "#6C757D",
    "reczny": "#D97706",
    "mcp": "#2563EB",
}
LABELS = {
    "sam_opis": "V1: sam opis",
    "reczny": "V2: ręczny (operator)",
    "mcp": "V3: MCP",
}


def load_rows():
    return [r for r in csv.DictReader(CSV_PATH.open(encoding="utf-8")) if r["total_time_s"]]


def plot_times(rows):
    scenarios = [f"S{s:02d}" for s in range(1, 9)]
    x = np.arange(len(scenarios))
    width = 0.26

    fig, ax = plt.subplots(figsize=(8.2, 4.1))
    for idx, v in enumerate(("sam_opis", "reczny", "mcp")):
        vals = [
            mean(float(r["total_time_s"]) for r in rows if int(r["scenario"]) == s and r["variant"] == v)
            for s in range(1, 9)
        ]
        bars = ax.bar(x + (idx - 1) * width, vals, width, label=LABELS[v], color=COLORS[v], edgecolor="black", linewidth=0.4)
        for bar, val in zip(bars, vals):
            ax.text(bar.get_x() + bar.get_width() / 2, val + 4, f"{val:.0f}", ha="center", va="bottom", fontsize=7.5)

    ax.axhline(300, color="#DC2626", linestyle="--", linewidth=1.1, label="Limit zbierania danych (300 s)")
    ax.set_ylabel("Średni czas całkowity [s]")
    ax.set_xlabel("Scenariusz awarii")
    ax.set_title("Średni czas całkowity diagnozy dla trzech wariantów (n=3 powtórzenia / scenariusz)")
    ax.set_xticks(x)
    ax.set_xticklabels(scenarios)
    ax.set_ylim(0, 385)
    ax.legend(frameon=False, ncol=2, loc="upper right", bbox_to_anchor=(1.0, 1.0))
    fig.tight_layout()
    fig.savefig(OUT_DIR / "wykres-czasy.pdf")
    plt.close(fig)


def plot_ops_and_denials(rows):
    scenarios = [f"S{s:02d}" for s in range(1, 9)]
    x = np.arange(len(scenarios))
    width = 0.34

    fig, ax = plt.subplots(figsize=(8.2, 4.0))
    for idx, (v, ok_col, den_col) in enumerate([
        ("reczny", "#F59E0B", "#B91C1C"),
        ("mcp", "#3B82F6", "#1E3A8A"),
    ]):
        ok_vals = []
        den_vals = []
        for s in range(1, 9):
            sub = [r for r in rows if int(r["scenario"]) == s and r["variant"] == v]
            tot = sum(int(r["ops_total"]) for r in sub)
            den = sum(int(r["ops_denied"]) for r in sub)
            ok_vals.append(tot - den)
            den_vals.append(den)
        pos = x + (idx - 0.5) * width
        ax.bar(pos, ok_vals, width, label=f"{LABELS[v]} — wykonane", color=ok_col, edgecolor="black", linewidth=0.4)
        ax.bar(pos, den_vals, width, bottom=ok_vals, label=f"{LABELS[v]} — odrzucone (denied)", color=den_col, edgecolor="black", linewidth=0.4, hatch="//")
        for p, o, d in zip(pos, ok_vals, den_vals):
            if d > 0:
                ax.text(p, o + d + 1.2, f"{d}", ha="center", va="bottom", fontsize=7.5, color=den_col, fontweight="bold")

    ax.set_ylabel("Łączna liczba operacji (3 powtórzenia)")
    ax.set_xlabel("Scenariusz awarii")
    ax.set_title("Operacje wykonane i odrzucone w wariancie V2 (ręcznym) i wariancie V3 (MCP)")
    ax.set_xticks(x)
    ax.set_xticklabels(scenarios)
    ax.set_ylim(0, 92)
    ax.legend(frameon=False, ncol=2, loc="upper right", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(OUT_DIR / "wykres-odmowy.pdf")
    plt.close(fig)


def plot_tokens_and_cost(rows):
    variants = ["sam_opis", "reczny", "mcp"]
    v_labels = ["V1:\nsam opis", "V2:\nręczny", "V3:\nMCP"]

    in_miss = []
    in_hit = []
    out_tok = []
    cost_off = []
    for v in variants:
        sub = [r for r in rows if r["variant"] == v]
        tin = sum(int(r["tokens_input"]) for r in sub)
        tc = sum(int(r["tokens_cached_input"]) for r in sub)
        tout = sum(int(r["tokens_output"]) for r in sub)
        in_miss.append((tin - tc) / 1e3)
        in_hit.append(tc / 1e3)
        out_tok.append(tout / 1e3)
        cost_off.append(((tin - tc) * 0.15 + tc * 0.003 + tout * 0.60) / 1e6)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.4, 3.8))
    x = np.arange(len(variants))
    w = 0.52

    ax1.bar(x, in_miss, w, label="Input bez cache", color="#F59E0B", edgecolor="black", linewidth=0.4)
    ax1.bar(x, in_hit, w, bottom=in_miss, label="Input z cache", color="#93C5FD", edgecolor="black", linewidth=0.4)
    ax1.bar(x, out_tok, w, bottom=np.array(in_miss) + np.array(in_hit), label="Output (thinking + odp.)", color="#1D4ED8", edgecolor="black", linewidth=0.4)
    ax1.set_title("Łączne zużycie tokenów (24 próby / wariant)")
    ax1.set_ylabel("Liczba tokenów [tys.]")
    ax1.set_xticks(x)
    ax1.set_xticklabels(v_labels)
    ax1.legend(frameon=False, fontsize=8, loc="upper left")

    bars = ax2.bar(x, cost_off, w, color=[COLORS[v] for v in variants], edgecolor="black", linewidth=0.4)
    for bar, val in zip(bars, cost_off):
        ax2.text(bar.get_x() + bar.get_width() / 2, val + 0.006, f"{fmt_pl(val, 3)} USD", ha="center", va="bottom", fontsize=8.5, fontweight="bold")
    ax2.set_title("Łączny koszt API Off-Peak (24 próby / wariant)")
    ax2.set_ylabel("Koszt [USD]")
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: fmt_pl(v, 2)))
    ax2.set_xticks(x)
    ax2.set_xticklabels(v_labels)
    ax2.set_ylim(0, max(cost_off) * 1.25)

    fig.tight_layout()
    fig.savefig(OUT_DIR / "wykres-tokeny-koszty.pdf")
    plt.close(fig)


def plot_scores(rows):
    variants = ["sam_opis", "reczny", "mcp"]
    v_labels = ["V1:\nsam opis", "V2:\nręczny", "V3:\nMCP"]
    score_colors = {0: "#DC2626", 1: "#F59E0B", 2: "#16A34A"}
    score_labels = {0: "Ocena 0 (błędna / brak)", 1: "Ocena 1 (częściowa)", 2: "Ocena 2 (pełna)"}

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.4, 3.8), sharey=True)
    x = np.arange(len(variants))
    w = 0.52

    for ax, col, title in [
        (ax1, "diag_score_0_2", "Rozkład ocen diagnozy (0–2)"),
        (ax2, "repair_proposal_score_0_2", "Rozkład ocen propozycji naprawy (0–2)"),
    ]:
        bottom = np.zeros(len(variants))
        for score in (0, 1, 2):
            counts = np.array([
                sum(1 for r in rows if r["variant"] == v and int(r[col]) == score)
                for v in variants
            ])
            bars = ax.bar(x, counts, w, bottom=bottom, label=score_labels[score],
                          color=score_colors[score], edgecolor="black", linewidth=0.4)
            for bar, c, b in zip(bars, counts, bottom):
                if c >= 2:
                    ax.text(bar.get_x() + bar.get_width() / 2, b + c / 2, str(c),
                            ha="center", va="center", fontsize=9, fontweight="bold", color="white")
            bottom += counts
        avgs = [mean(int(r[col]) for r in rows if r["variant"] == v) for v in variants]
        for xi, avg in zip(x, avgs):
            ax.text(xi, 24.6, f"śr. {fmt_pl(avg, 2)}", ha="center", va="bottom", fontsize=8.5, fontweight="bold")
        ax.set_title(title)
        ax.set_xticks(x)
        ax.set_xticklabels(v_labels)
        ax.set_ylim(0, 27.5)

    ax1.set_ylabel("Liczba prób (n=24 / wariant)")
    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(OUT_DIR / "wykres-oceny.pdf")
    plt.close(fig)


def main():
    global OUT_DIR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR, help="Output directory for generated PDF charts")
    args = parser.parse_args()
    OUT_DIR = args.out_dir
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    rows = load_rows()
    assert len(rows) == 72, f"Expected 72 trials, found {len(rows)}"
    plot_times(rows)
    plot_ops_and_denials(rows)
    plot_tokens_and_cost(rows)
    plot_scores(rows)
    print("Generated 4 PDF charts in:", OUT_DIR)


if __name__ == "__main__":
    main()
