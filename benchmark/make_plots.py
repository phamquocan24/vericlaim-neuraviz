"""Generate 4 publication-grade Stage 4 evaluation plots from ablation_results.json."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

CONFIG_LABELS = {
    "A_PURE_LLM": "A: Pure LLM\n(Raw Text)",
    "B_LLM_DOCLING": "B: LLM +\nDocling Tables",
    "C_VERICLAIM_FULL": "C: VeriClaim\nFull",
}
COLORS = ["#94a3b8", "#38bdf8", "#10b981"]


def make_plots(results_path: Path, out_dir: Path) -> None:
    data = json.loads(results_path.read_text(encoding="utf-8"))
    summary = data["summary"]
    out_dir.mkdir(parents=True, exist_ok=True)

    configs = ["A_PURE_LLM", "B_LLM_DOCLING", "C_VERICLAIM_FULL"]
    labels = [CONFIG_LABELS[c] for c in configs]
    split_tag = f"{data.get('split', 'eval')} ({data.get('model_id', '')})"

    # --- Plot 1: Core 3-Way Ablation Metrics ---
    metrics = [
        ("macro_f1", "Macro-F1"),
        ("evidence_attribution_accuracy", "Evidence Attribution\nAccuracy"),
        ("evidence_grounding_precision", "Evidence Grounding\nPrecision"),
        ("abstention_precision", "Abstention\nPrecision"),
    ]
    x = np.arange(len(metrics))
    width = 0.25

    fig, ax = plt.subplots(figsize=(9, 4.8), dpi=180)
    for idx, cfg in enumerate(configs):
        ov = summary[cfg]["overall"]
        vals = [ov.get(m[0], 0.0) * 100 for m in metrics]
        bars = ax.bar(x + (idx - 1) * width, vals, width, label=labels[idx].replace("\n", " "), color=COLORS[idx])
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 1.2, f"{v:.1f}%", ha="center", va="bottom", fontsize=8)

    ax.set_ylabel("Score (%)")
    ax.set_ylim(0, 112)
    ax.set_xticks(x)
    ax.set_xticklabels([m[1] for m in metrics])
    ax.set_title(f"Fair 3-Way Ablation — {split_tag}")
    ax.legend(frameon=False, loc="upper left")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(out_dir / "plot1_ablation_metrics.png")
    plt.close(fig)

    # --- Plot 2: Author Protection (False-Contradiction Rate & Hallucinated Evidence Rate) ---
    fig, ax = plt.subplots(figsize=(7.5, 4.4), dpi=180)
    x2 = np.arange(len(configs))
    fcr = [summary[c]["overall"].get("false_contradiction_rate", 0.0) * 100 for c in configs]
    hal = [summary[c]["overall"].get("hallucinated_evidence_rate", 0.0) * 100 for c in configs]
    w2 = 0.34
    b1 = ax.bar(x2 - w2 / 2, fcr, w2, label="False-Contradiction Rate ↓", color="#f43f5e")
    b2 = ax.bar(x2 + w2 / 2, hal, w2, label="Hallucinated Evidence Rate ↓", color="#f59e0b")
    for bars in (b1, b2):
        for b in bars:
            h = b.get_height()
            ax.text(b.get_x() + b.get_width() / 2, h + 0.8, f"{h:.1f}%", ha="center", va="bottom", fontsize=8)
    ax.set_ylabel("Error Rate (%) — Lower is Better")
    ax.set_ylim(0, max(25.0, max(fcr + hal) + 10.0))
    ax.set_xticks(x2)
    ax.set_xticklabels(labels)
    ax.set_title(f"Author Protection & Hallucination Control — {split_tag}")
    ax.legend(frameon=False)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(out_dir / "plot2_false_contradiction.png")
    plt.close(fig)

    # --- Plot 3: Marginal Disaggregation by Domain & Format (Config C) ---
    c_sum = summary["C_VERICLAIM_FULL"]
    doms = c_sum.get("by_domain", {})
    fmts = c_sum.get("by_format", {})

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10, 4.2), dpi=180)
    if doms:
        d_keys = list(doms.keys())
        d_vals = [doms[k].get("evidence_attribution_accuracy", 0.0) * 100 for k in d_keys]
        d_lbls = [f"{k}\n(n={doms[k]['count']})" for k in d_keys]
        bars = ax1.bar(d_lbls, d_vals, color="#0ea5e9")
        for b, v in zip(bars, d_vals):
            ax1.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontsize=8)
    ax1.set_title("VeriClaim Full — By Domain (Marginal)")
    ax1.set_ylabel("Evidence Attribution Accuracy (%)")
    ax1.set_ylim(0, 112)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)

    if fmts:
        f_keys = list(fmts.keys())
        f_vals = [fmts[k].get("evidence_attribution_accuracy", 0.0) * 100 for k in f_keys]
        f_lbls = [f"{k.upper()}\n(n={fmts[k]['count']})" for k in f_keys]
        bars = ax2.bar(f_lbls, f_vals, color="#10b981")
        for b, v in zip(bars, f_vals):
            ax2.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontsize=8)
    ax2.set_title("VeriClaim Full — By Format (Marginal)")
    ax2.set_ylim(0, 112)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)

    fig.tight_layout()
    fig.savefig(out_dir / "plot3_disaggregation.png")
    plt.close(fig)

    # --- Plot 4: Human Manual Audit Time vs VeriClaim Audit Latency ---
    human = data.get("human_timing", {})
    if human.get("timed_claims", 0) > 0:
        h_med = float(human.get("median_sec_per_claim", 0.0))
        vc_lat = float(summary["C_VERICLAIM_FULL"]["overall"].get("mean_latency_sec", 0.0))
        fig, ax = plt.subplots(figsize=(6.5, 4.0), dpi=180)
        bars = ax.bar(
            [f"Human Manual\n(median, n={human['timed_claims']})", "VeriClaim Full\n(mean per claim)"],
            [h_med, vc_lat],
            color=["#64748b", "#10b981"],
            width=0.45,
        )
        for b in bars:
            v = b.get_height()
            ax.text(b.get_x() + b.get_width() / 2, v + 0.8, f"{v:.2f}s", ha="center", va="bottom", fontsize=9)
        ax.set_ylabel("Seconds per Claim")
        ax.set_title("Measured Verification Time: Human Manual vs. VeriClaim")
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        fig.tight_layout()
        fig.savefig(out_dir / "plot4_audit_time.png")
        plt.close(fig)

    print(f"Generated Stage 4 plots in {out_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Stage 4 plots from ablation_results.json")
    parser.add_argument("--results", default="artifacts/stage4_evaluation/ablation_results.json")
    parser.add_argument("--out-dir", default="artifacts/stage4_evaluation/plots")
    args = parser.parse_args()
    make_plots(Path(args.results), Path(args.out_dir))


if __name__ == "__main__":
    main()
