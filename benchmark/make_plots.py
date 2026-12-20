"""Generate 5 publication-grade 300-DPI Stage 4 evaluation plots from ablation_results.json."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

CONFIG_LABELS = {
    "A_PURE_LLM": "A: Pure LLM\n(Raw Prose)",
    "B_LLM_DOCLING": "B: LLM + Canonical\nTables (Pre-Verifier)",
    "C_VERICLAIM_FULL": "C: VeriClaim Full\n(Deterministic Verifier)",
}
COLORS = ["#94a3b8", "#38bdf8", "#10b981"]


def make_plots(
    results_path: Path,
    out_dir: Path,
    stress_results_path: Optional[Path] = None,
) -> None:
    data = json.loads(results_path.read_text(encoding="utf-8"))
    summary = data["summary"]
    out_dir.mkdir(parents=True, exist_ok=True)

    configs = ["A_PURE_LLM", "B_LLM_DOCLING", "C_VERICLAIM_FULL"]
    labels = [CONFIG_LABELS[c] for c in configs]
    total_n = summary["C_VERICLAIM_FULL"]["overall"].get("count", 0)
    num_docs = len({r.get("document_id") for r in data.get("raw", {}).get("C_VERICLAIM_FULL", []) if r.get("document_id")})
    model_id = data.get("model_id", "gemini-3.1-flash-lite")
    split_tag = f"{data.get('split', 'holdout_locked')} · N={total_n} claims ({num_docs} docs) · {model_id} (temp=0.0)"

    # --- Plot 1: Core 3-Way Ablation Metrics (Main Holdout) ---
    metrics = [
        ("tabular_cell_attribution_accuracy", "Tabular Cell\nAttribution Acc"),
        ("evidence_attribution_accuracy", "Overall Evidence\nAttribution Acc"),
        ("evidence_citation_match_rate", "Pre-Verifier Citation\nMatch Rate"),
        ("abstention_precision", "Abstention\nPrecision"),
        ("macro_f1", "Verdict\nMacro-F1"),
    ]
    x = np.arange(len(metrics))
    width = 0.25

    fig, ax = plt.subplots(figsize=(10.5, 5.0), dpi=300)
    for idx, cfg in enumerate(configs):
        ov = summary[cfg]["overall"]
        vals = [ov.get(m[0], 0.0) * 100 for m in metrics]
        bars = ax.bar(
            x + (idx - 1) * width,
            vals,
            width,
            label=labels[idx].replace("\n", " "),
            color=COLORS[idx],
            edgecolor="#0f172a",
            linewidth=0.4,
        )
        for b, v in zip(bars, vals):
            ax.text(
                b.get_x() + b.get_width() / 2,
                v + 1.5,
                f"{v:.1f}%",
                ha="center",
                va="bottom",
                fontsize=8,
                fontweight="bold",
            )

    ax.set_ylabel("Score (%) — Higher is Better", fontsize=9.5, fontweight="bold")
    ax.set_ylim(0, 126)
    ax.set_xticks(x)
    ax.set_xticklabels([m[1] for m in metrics], fontsize=9)
    ax.set_title(f"Fair 3-Way Ablation — {split_tag}", fontsize=10.5, fontweight="bold", pad=12)
    ax.legend(frameon=True, facecolor="#ffffff", edgecolor="#cbd5e1", loc="upper left", ncol=3, fontsize=8.2)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(out_dir / "plot1_ablation_metrics.png", dpi=300, bbox_inches="tight", pad_inches=0.18)
    plt.close(fig)

    # --- Plot 2: Author Protection (False-Contradiction Rate & Hallucinated Evidence Rate) ---
    fig, ax = plt.subplots(figsize=(8.4, 4.6), dpi=300)
    x2 = np.arange(len(configs))
    fcr = [summary[c]["overall"].get("false_contradiction_rate", 0.0) * 100 for c in configs]
    hal = [summary[c]["overall"].get("hallucinated_evidence_rate", 0.0) * 100 for c in configs]
    w2 = 0.34
    b1 = ax.bar(
        x2 - w2 / 2,
        fcr,
        w2,
        label="False-Contradiction Rate ↓ (Author Protection)",
        color="#f43f5e",
        edgecolor="#0f172a",
        linewidth=0.4,
    )
    b2 = ax.bar(
        x2 + w2 / 2,
        hal,
        w2,
        label="Hallucinated Evidence Acceptance Rate ↓",
        color="#f59e0b",
        edgecolor="#0f172a",
        linewidth=0.4,
    )
    for bars in (b1, b2):
        for b in bars:
            h = b.get_height()
            ax.text(
                b.get_x() + b.get_width() / 2,
                h + 0.9,
                f"{h:.1f}%",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )
    ax.set_ylabel("Error Rate (%) — Lower is Better", fontsize=9.5, fontweight="bold")
    ax.set_ylim(0, max(28.0, max(fcr + hal) + 12.0))
    ax.set_xticks(x2)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_title(f"Author Protection & Hallucination Control — {split_tag}", fontsize=10.2, fontweight="bold", pad=12)
    ax.legend(frameon=True, facecolor="#ffffff", edgecolor="#cbd5e1", fontsize=8.5)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(out_dir / "plot2_false_contradiction.png", dpi=300, bbox_inches="tight", pad_inches=0.18)
    plt.close(fig)

    # --- Plot 3: Marginal Disaggregation by Domain & Format (Config C) ---
    c_sum = summary["C_VERICLAIM_FULL"]
    doms = c_sum.get("by_domain", {})
    fmts = c_sum.get("by_format", {})

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.6, 4.5), dpi=300)
    if doms:
        d_keys = list(doms.keys())
        d_vals = [doms[k].get("evidence_attribution_accuracy", 0.0) * 100 for k in d_keys]
        d_lbls = [f"{k.replace('_', '/')}\n(n={doms[k]['count']})" for k in d_keys]
        bars = ax1.bar(d_lbls, d_vals, color="#0ea5e9", width=0.55, edgecolor="#0f172a", linewidth=0.4)
        for b, v in zip(bars, d_vals):
            ax1.text(
                b.get_x() + b.get_width() / 2,
                v + 1.8,
                f"{v:.1f}%",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )
    ax1.set_title("VeriClaim Full — By Domain (Marginal)", fontsize=10, fontweight="bold")
    ax1.set_ylabel("Evidence Attribution Accuracy (%)", fontsize=9.2, fontweight="bold")
    ax1.set_ylim(0, 118)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)

    if fmts:
        f_keys = list(fmts.keys())
        f_vals = [fmts[k].get("evidence_attribution_accuracy", 0.0) * 100 for k in f_keys]
        f_lbls = [f"{k.upper()}\n(n={fmts[k]['count']})" for k in f_keys]
        bars = ax2.bar(f_lbls, f_vals, color="#10b981", width=0.55, edgecolor="#0f172a", linewidth=0.4)
        for b, v in zip(bars, f_vals):
            ax2.text(
                b.get_x() + b.get_width() / 2,
                v + 1.8,
                f"{v:.1f}%",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )
    ax2.set_title("VeriClaim Full — By Document Format (Marginal)", fontsize=10, fontweight="bold")
    ax2.set_ylabel("Evidence Attribution Accuracy (%)", fontsize=9.2, fontweight="bold")
    ax2.set_ylim(0, 118)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)

    fig.suptitle(f"Marginal Disaggregation Across Domains & Formats ({model_id})", fontsize=10.5, fontweight="bold", y=1.02)
    fig.tight_layout()
    fig.savefig(out_dir / "plot3_disaggregation.png", dpi=300, bbox_inches="tight", pad_inches=0.18)
    plt.close(fig)

    # --- Plot 4: Scope-Separated Latency Breakdown (or Apples-to-Apples Human Stopwatch if >= 15 claims & >= 10s) ---
    human = data.get("human_timing", {})
    timed_n = int(human.get("timed_claims", 0) or 0)
    h_med = float(human.get("median_sec_per_claim", 0.0) or 0.0)
    c_recs = data.get("raw", {}).get("C_VERICLAIM_FULL", [])
    c_lats = sorted(float(r.get("latency_sec", 0.0)) for r in c_recs) if c_recs else [0.0]
    c_med = c_lats[len(c_lats) // 2] if c_lats else 0.0
    ver_only_ms = float(summary["C_VERICLAIM_FULL"]["overall"].get("mean_verifier_latency_sec", 0.0)) * 1000.0

    if timed_n >= 15 and h_med >= 10.0:
        fig, ax = plt.subplots(figsize=(7.6, 4.3), dpi=300)
        bar_labels = [
            f"Human Manual Audit\n(Median, n={timed_n})",
            f"VeriClaim Stage 2+3\n(Median/Claim, LLM Included)",
            "Python Verifier Only\n(verifier.py, LLM Excluded)",
        ]
        bar_vals = [h_med, c_med, ver_only_ms / 1000.0]
        bars = ax.bar(bar_labels, bar_vals, color=["#64748b", "#0ea5e9", "#10b981"], width=0.48, edgecolor="#0f172a", linewidth=0.4)
        for b in bars:
            v = b.get_height()
            ax.text(b.get_x() + b.get_width() / 2, v + max(0.5, h_med * 0.03), f"{v:.2f}s", ha="center", va="bottom", fontsize=8.5, fontweight="semibold")
        ax.set_ylabel("Seconds per Claim (Median vs. Median)", fontsize=9.2, fontweight="bold")
        ax.set_ylim(0, h_med * 1.22)
        ax.set_title("Scope-Aligned Verification Time: Human Stopwatch vs. VeriClaim", fontsize=10.2, fontweight="bold", pad=12)
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        fig.tight_layout()
        fig.savefig(out_dir / "plot4_audit_time.png", dpi=300, bbox_inches="tight", pad_inches=0.18)
        plt.close(fig)
    else:
        fig, ax = plt.subplots(figsize=(9.2, 4.4), dpi=300)
        lat_a = float(summary["A_PURE_LLM"]["overall"].get("mean_latency_sec", 0.0))
        lat_b = float(summary["B_LLM_DOCLING"]["overall"].get("mean_latency_sec", 0.0))
        lat_c = float(summary["C_VERICLAIM_FULL"]["overall"].get("mean_latency_sec", 0.0))
        lat_v = float(summary["C_VERICLAIM_FULL"]["overall"].get("mean_verifier_latency_sec", 0.0))
        bar_labels = [
            "A: Pure LLM\n(Raw Prose LLM)",
            "B: Retrieval + LLM\n(Canonical Tables)",
            "C: VeriClaim Stage 2+3\n(LLM + Verifier Included)",
            "Python Verifier Only\n(verifier.py, No LLM)",
        ]
        bar_vals = [lat_a, lat_b, lat_c, lat_v]
        bars = ax.bar(
            bar_labels,
            bar_vals,
            color=["#94a3b8", "#38bdf8", "#0ea5e9", "#10b981"],
            width=0.5,
            edgecolor="#0f172a",
            linewidth=0.4,
        )
        top_max = max(max(bar_vals), 0.5)
        for idx_b, b in enumerate(bars):
            v = b.get_height()
            lbl = f"{v * 1000:.1f} ms" if idx_b == 3 and v < 0.05 else f"{v:.2f}s"
            ax.text(
                b.get_x() + b.get_width() / 2,
                v + top_max * 0.04,
                lbl,
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )
        ax.set_ylabel("Mean Seconds per Claim (Batched Stage 2+3)", fontsize=9.2, fontweight="bold")
        ax.set_ylim(0, top_max * 1.28)
        ax.set_title(
            f"Automated Per-Claim Verification Latency Breakdown ({model_id})\n"
            "[Document Cold-Parse Reported Separately; Automated Click Timing Excluded]",
            fontsize=9.5,
            fontweight="bold",
            pad=10,
        )
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        fig.tight_layout()
        fig.savefig(out_dir / "plot4_audit_time.png", dpi=300, bbox_inches="tight", pad_inches=0.18)
        plt.close(fig)

    # --- Plot 5: Verifier Safety / Stress Set Comparison (Config B vs Config C) ---
    s_path = stress_results_path or Path("artifacts/stage4_stress/ablation_results.json")
    if s_path and s_path.is_file():
        s_data = json.loads(s_path.read_text(encoding="utf-8"))
        if not s_data.get("dry_run", False) and "summary" in s_data:
            s_sum = s_data["summary"]
            s_n = s_sum["C_VERICLAIM_FULL"]["overall"].get("count", 0)
            s_metrics = [
                ("tabular_cell_attribution_accuracy", "Tabular Cell\nAttribution ↑"),
                ("evidence_attribution_accuracy", "Overall Evidence\nAttribution ↑"),
                ("numeric_mismatch_detection_rate", "Contradiction /\nTrap Recall ↑"),
                ("false_contradiction_rate", "False-Contradiction\nRate ↓"),
                ("hallucinated_evidence_rate", "Hallucinated\nEvidence ↓"),
            ]
            xs = np.arange(len(s_metrics))
            ws = 0.34
            fig, ax = plt.subplots(figsize=(9.8, 4.7), dpi=300)
            b_vals = [s_sum["B_LLM_DOCLING"]["overall"].get(m[0], 0.0) * 100 for m in s_metrics]
            c_vals = [s_sum["C_VERICLAIM_FULL"]["overall"].get(m[0], 0.0) * 100 for m in s_metrics]
            bb = ax.bar(
                xs - ws / 2,
                b_vals,
                ws,
                label="B: LLM + Canonical Tables (No Verifier)",
                color="#38bdf8",
                edgecolor="#0f172a",
                linewidth=0.4,
            )
            bc = ax.bar(
                xs + ws / 2,
                c_vals,
                ws,
                label="C: VeriClaim Full (Deterministic Python Verifier v2.1)",
                color="#10b981",
                edgecolor="#0f172a",
                linewidth=0.4,
            )
            for bars in (bb, bc):
                for b in bars:
                    v = b.get_height()
                    ax.text(
                        b.get_x() + b.get_width() / 2,
                        v + 1.5,
                        f"{v:.1f}%",
                        ha="center",
                        va="bottom",
                        fontsize=8.2,
                        fontweight="bold",
                    )
            ax.set_ylabel("Rate (%)", fontsize=9.5, fontweight="bold")
            ax.set_ylim(0, 118)
            ax.set_xticks(xs)
            ax.set_xticklabels([m[1] for m in s_metrics], fontsize=9)
            ax.set_title(
                f"Verifier Safety / Stress Evaluation (B vs. C) — N={s_n} Safety-Trap Claims · {s_data.get('model_id', model_id)}",
                fontsize=10.2,
                fontweight="bold",
                pad=12,
            )
            ax.legend(frameon=True, facecolor="#ffffff", edgecolor="#cbd5e1", loc="upper right", fontsize=8.5)
            ax.grid(axis="y", linestyle="--", alpha=0.35)
            fig.tight_layout()
            fig.savefig(out_dir / "plot5_verifier_stress.png", dpi=300, bbox_inches="tight", pad_inches=0.18)
            plt.close(fig)

    print(f"Generated 300-DPI Stage 4 plots in {out_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 300-DPI Stage 4 plots from ablation_results.json")
    parser.add_argument("--results", default="artifacts/stage4_evaluation/ablation_results.json")
    parser.add_argument("--stress-results", default="artifacts/stage4_stress/ablation_results.json")
    parser.add_argument("--out-dir", default="artifacts/stage4_evaluation/plots")
    args = parser.parse_args()
    make_plots(Path(args.results), Path(args.out_dir), stress_results_path=Path(args.stress_results))


if __name__ == "__main__":
    main()
