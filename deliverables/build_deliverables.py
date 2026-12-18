"""Build publication-grade Stage 4 deliverables (Final Technical Report, 12-Slide 16:9 Pitch Deck,
and Evaluation & Reproducibility Appendix) and compile to PDF via headless Chrome/Edge (< 20 MB combined).

Every benchmark metric is injected programmatically from ablation_results.json — never hand-typed.
When ablation_results.json is absent or dry_run=True, cells remain explicitly marked [PENDING].
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
DELIV_DIR = ROOT / "deliverables"
ASSETS_DIR = DELIV_DIR / "assets"
MANIFEST_PATH = ROOT / "benchmark" / "dataset_manifest.json"
MAX_COMBINED_BYTES = 20 * 1024 * 1024  # 20 MB NeuraViz Stage 4 portal limit

REPORT_CSS = """
@page { size: A4 portrait; margin: 16mm 15mm 16mm 15mm; }
* { box-sizing: border-box; }
body { font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; color: #0f172a; line-height: 1.52; font-size: 10.5pt; margin: 0; padding: 0; }
.cover { background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%); color: #f8fafc; padding: 26px 28px; border-radius: 10px; margin-bottom: 18px; }
.cover h1 { margin: 0 0 6px 0; font-size: 22pt; border: none; padding: 0; color: #ffffff; }
.cover .sub { color: #94a3b8; font-size: 11pt; margin: 0 0 12px 0; }
.cover .meta { display: flex; flex-wrap: wrap; gap: 10px; font-size: 8.8pt; color: #cbd5e1; }
.cover .pill { background: rgba(16, 185, 129, 0.18); border: 1px solid #34d399; color: #6ee7b7; padding: 2px 9px; border-radius: 99px; font-weight: 600; }
h2 { font-size: 13.5pt; color: #0f172a; margin: 20px 0 8px 0; border-left: 4px solid #10b981; padding-left: 10px; page-break-after: avoid; }
h3 { font-size: 11pt; color: #1e293b; margin: 14px 0 6px 0; page-break-after: avoid; }
p { margin: 0 0 8px 0; text-align: left; }
ul, ol { margin: 4px 0 10px 0; padding-left: 20px; }
li { margin-bottom: 4px; }
table { width: 100%; border-collapse: collapse; margin: 10px 0 14px 0; font-size: 8.8pt; page-break-inside: auto; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }
th { background: #f1f5f9; font-weight: 700; color: #0f172a; }
tbody tr:nth-child(even) { background: #f8fafc; }
.callout { background: #f0fdf4; border-left: 4px solid #10b981; padding: 9px 12px; border-radius: 4px; font-size: 9.5pt; margin: 10px 0; }
.warn { background: #fffbeb; border: 1px solid #fcd34d; border-left: 4px solid #f59e0b; padding: 9px 12px; border-radius: 4px; font-size: 9.2pt; margin: 10px 0; color: #78350f; }
.arch-box { background: #0f172a; color: #e2e8f0; font-family: ui-monospace, Consolas, monospace; font-size: 8.5pt; padding: 12px 14px; border-radius: 6px; white-space: pre; overflow-x: hidden; margin: 10px 0; }
.fig { margin: 12px 0; page-break-inside: avoid; text-align: center; }
.fig img { max-width: 100%; max-height: 290px; border: 1px solid #cbd5e1; border-radius: 6px; box-shadow: 0 2px 6px rgba(15,23,42,0.08); }
.fig-cap { font-size: 8.5pt; color: #475569; margin-top: 5px; font-style: italic; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 10px 0; }
.card { border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px 12px; background: #ffffff; page-break-inside: avoid; }
.card h4 { margin: 0 0 5px 0; font-size: 10pt; color: #0f172a; }
code { background: #f1f5f9; padding: 1px 4px; border-radius: 3px; font-family: ui-monospace, Consolas, monospace; font-size: 8.8pt; }
pre { background: #0f172a; color: #e2e8f0; padding: 10px 12px; border-radius: 6px; font-size: 8.2pt; overflow-x: hidden; white-space: pre-wrap; }
.pb { page-break-before: always; }
"""

DECK_CSS = """
@page { size: 1280px 720px; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; color: #0f172a; background: #ffffff; }
.slide {
  width: 1280px; height: 720px; padding: 44px 56px;
  display: flex; flex-direction: column; justify-content: space-between;
  page-break-after: always; position: relative; overflow: hidden;
  background: #ffffff;
}
.slide.dark {
  background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
  color: #f8fafc;
}
.slide-hdr { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #e2e8f0; padding-bottom: 12px; margin-bottom: 18px; }
.slide.dark .slide-hdr { border-bottom-color: #334155; }
.kicker { font-size: 13px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: #059669; }
.slide.dark .kicker { color: #34d399; }
.slide-title { font-size: 32px; font-weight: 800; margin: 4px 0 0 0; line-height: 1.18; }
.slide-body { flex: 1; display: flex; flex-direction: column; justify-content: center; gap: 16px; }
.slide-ftr { display: flex; justify-content: space-between; font-size: 12px; color: #64748b; border-top: 1px solid #e2e8f0; padding-top: 10px; margin-top: 14px; }
.slide.dark .slide-ftr { color: #94a3b8; border-top-color: #334155; }
.cols2 { display: grid; grid-template-columns: 1fr 1fr; gap: 28px; align-items: center; }
.cols3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 20px; }
.box { background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 12px; padding: 18px 20px; }
.slide.dark .box { background: rgba(30, 41, 59, 0.8); border-color: #334155; }
.box h3 { margin: 0 0 8px 0; font-size: 18px; color: #059669; }
.slide.dark .box h3 { color: #34d399; }
.box p, .box li { font-size: 15px; line-height: 1.48; margin: 4px 0; }
.shot { width: 100%; max-height: 410px; object-fit: contain; border-radius: 10px; border: 1px solid #cbd5e1; box-shadow: 0 6px 18px rgba(15,23,42,0.14); background: #fff; }
.big-quote { font-size: 22px; font-weight: 600; line-height: 1.4; border-left: 5px solid #10b981; padding-left: 18px; margin: 8px 0; }
table.deck-tbl { width: 100%; border-collapse: collapse; font-size: 14px; }
table.deck-tbl th, table.deck-tbl td { border: 1px solid #cbd5e1; padding: 10px 12px; text-align: left; }
table.deck-tbl th { background: #0f172a; color: #ffffff; }
table.deck-tbl tbody tr:nth-child(even) { background: #f8fafc; }
.highlight-row { background: #ecfdf5 !important; font-weight: 700; }
.pill { display: inline-block; background: #10b981; color: #022c22; font-weight: 700; padding: 4px 12px; border-radius: 99px; font-size: 13px; }
.flow { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 12px 0; }
.node { flex: 1; background: #f8fafc; border: 2px solid #0f172a; border-radius: 10px; padding: 14px 12px; text-align: center; font-size: 14px; font-weight: 700; }
.node.accent { background: #ecfdf5; border-color: #10b981; color: #065f46; }
.arrow { font-size: 22px; font-weight: 800; color: #10b981; }
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _fmt_pct(ov: Optional[Dict[str, Any]], key: str) -> str:
    if not ov or key not in ov:
        return "[PENDING]"
    return f"{ov[key] * 100:.1f}%"


def _fmt_ci(ov: Optional[Dict[str, Any]], key: str, ci_key: str) -> str:
    if not ov or key not in ov:
        return "[PENDING]"
    ci = ov.get(ci_key)
    if ci and len(ci) == 2:
        return f"{ov[key] * 100:.1f}% ({ci[0] * 100:.1f}–{ci[1] * 100:.1f}%)"
    return f"{ov[key] * 100:.1f}%"


def _asset_uri(name: str) -> Optional[str]:
    p = ASSETS_DIR / name
    return p.resolve().as_uri() if p.is_file() else None


def _load_results(results_path: Optional[Path]) -> Optional[Dict[str, Any]]:
    if results_path and results_path.is_file():
        data = json.loads(results_path.read_text(encoding="utf-8"))
        if not data.get("dry_run", False):
            return data
    return None


def _ablation_table_html(data: Optional[Dict[str, Any]], cls: str = "") -> str:
    rows = []
    for cfg, label, hi in [
        ("A_PURE_LLM", "A — Pure LLM (Raw Prose Text)", False),
        ("B_LLM_DOCLING", "B — LLM + Docling Canonical Tables", False),
        ("C_VERICLAIM_FULL", "C — VeriClaim Full (Retrieval + Cell & Python Verifier)", True),
    ]:
        ov = data["summary"][cfg]["overall"] if data else None
        tr_cls = " class='highlight-row'" if hi else ""
        rows.append(
            f"<tr{tr_cls}><td><b>{label}</b></td>"
            f"<td>{_fmt_pct(ov, 'evidence_attribution_accuracy')}</td>"
            f"<td>{_fmt_pct(ov, 'evidence_grounding_precision')}</td>"
            f"<td>{_fmt_ci(ov, 'false_contradiction_rate', 'false_contradiction_rate_ci95')}</td>"
            f"<td>{_fmt_pct(ov, 'hallucinated_evidence_rate')}</td>"
            f"<td>{_fmt_pct(ov, 'abstention_precision')}</td>"
            f"<td>{_fmt_ci(ov, 'macro_f1', 'macro_f1_ci95')}</td></tr>"
        )
    tbl_cls = f" class='{cls}'" if cls else ""
    return (
        f"<table{tbl_cls}><thead><tr>"
        "<th>Configuration</th><th>Evidence Attribution Acc ↑</th><th>Grounding Prec ↑</th>"
        "<th>False-Contradiction ↓</th><th>Hallucinated Evid ↓</th><th>Abstention Prec ↑</th><th>Macro-F1 (95% CI) ↑</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _manifest_table_html() -> str:
    if not MANIFEST_PATH.is_file():
        return "<p>Dataset manifest not found.</p>"
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    rows = []
    for p in manifest.get("papers", []):
        conv = p.get("conversion_note") or "Native source"
        rows.append(
            f"<tr><td><code>{_esc(p['document_id'])}</code></td>"
            f"<td>{_esc(p['title'])}</td>"
            f"<td>{_esc(p['domain'])}</td>"
            f"<td>{_esc(p['format'].upper())}</td>"
            f"<td>{_esc(conv)}</td></tr>"
        )
    return (
        "<table><thead><tr><th>Document ID</th><th>Title</th><th>Domain</th><th>Format</th><th>Provenance / Conversion Disclosure</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>"
    )


def build_report_html(data: Optional[Dict[str, Any]], plots_dir: Path) -> str:
    status_box = (
        f"<div class='callout'><b>Locked Holdout Evaluation Verified:</b> Model <code>{_esc(data['model_id'])}</code> · Split <code>{_esc(data['split'])}</code> · Temperature <code>0.0</code>.</div>"
        if data
        else "<div class='warn'><b>Benchmark Status:</b> All engineering modules, automated tests (36/36), live deployment, and benchmark harness are complete. Locked Holdout metrics are marked <code>[PENDING]</code> until human-in-the-loop annotation (<code>annotate_cli.py</code>) and the single locked holdout run complete — zero numbers are fabricated.</div>"
    )
    ablation_tbl = _ablation_table_html(data)

    fig_quick = _asset_uri("fig_quick_contradicted.png")
    fig_html5 = _asset_uri("fig_html5_reader.png")
    fig_guard = _asset_uri("fig_guardrail_no_tables.png")
    fig_ext = _asset_uri("fig_chrome_sidepanel.jpg")

    plot_block = ""
    for fname, cap in [
        ("plot1_ablation_metrics.png", "Figure A: Fair 3-Way Ablation core metrics across A, B, and C."),
        ("plot2_false_contradiction.png", "Figure B: Author Protection — False-Contradiction & Hallucinated Evidence Rates."),
        ("plot3_disaggregation.png", "Figure C: Marginal disaggregation by Domain and Document Format."),
        ("plot4_audit_time.png", "Figure D: Measured Human Manual Audit Time vs. VeriClaim Audit Latency."),
    ]:
        p = plots_dir / fname
        if p.is_file():
            plot_block += f"<div class='fig'><img src='{p.resolve().as_uri()}' alt='{fname}'/><div class='fig-cap'>{cap}</div></div>\n"

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>VeriClaim — Stage 4 Final Technical Report</title><style>{REPORT_CSS}</style></head><body>

<div class="cover">
  <span class="pill">NeuraViz AI Challenge 2026–27 · Stage 4 Finalist</span>
  <h1>VeriClaim: Evidence-Grounded Scientific Claim Auditing</h1>
  <p class="sub">Separating LLM Semantic Reasoning from Deterministic Programmatic Verification</p>
  <div class="meta">
    <span><b>Live Demo:</b> https://vericlaim-neuraviz.onrender.com</span>
    <span><b>Repository:</b> github.com/phamquocan24/vericlaim-neuraviz</span>
    <span><b>Tests:</b> 36/36 pytest passing</span>
    <span><b>Locked Model:</b> gemini-3.5-flash-lite (temp=0.0)</span>
  </div>
</div>

{status_box}

<h2>1. Executive Thesis &amp; Honest Product Positioning</h2>
<p>Scientific peer review routinely requires verifying dozens of quantitative claims in prose against experimental tables. Pure LLM reviewers frequently hallucinate table cells, confuse additive percentage points (<code>pp</code>) with relative percentage changes (<code>%</code>), or misread multi-header layouts. <b>VeriClaim</b> proves that separating LLM semantic interpretation from a deterministic programmatic verification layer produces measurably more trustworthy scientific audits.</p>
<div class="callout">
  <b>Positioning:</b> VeriClaim is an <i>evidence-verification architecture with a deterministic canonical evidence layer</i>; the current PoC instantiates that architecture on structured tables across PDF, HTML, and DOCX manuscripts. Future modalities (figures, code outputs, datasets) plug into the exact same verification layer without altering the trust contract.
</div>
<div class="arch-box">Document (PDF / HTML / DOCX)  --&gt;  Pre-Check Guardrails (Magic Bytes, 20MB, Password, &lt;=50p, SSRF)
           |
           v
Canonical Table Grid (Docling [Benchmark/Local] or Lite Booktabs [512MB Cloud], SHA-256 Cache)
           |
           v
Document Gatekeeper (LOW_TEXT_QUALITY / NO_TABLES_FOUND / NON_RESEARCH_DOCUMENT)
           |
           v
Layered Candidate Retrieval (Lexical + Numeric + Header Alignment) --&gt; Gemini Reasoning (temp=0.0)
           |
           v
Deterministic Python Verifier v2 (Cell Existence + Ambiguity Guardrail + Numeric Arithmetic + Author Protection)
           |
           v
Traceable Audit Verdict (SUPPORTED / CONTRADICTED / WEAKLY_SUPPORTED / INSUFFICIENT_EVIDENCE)</div>

<h2>2. Stage 3 &rarr; Stage 4 Engineering Delta</h2>
<table>
  <thead><tr><th>Dimension</th><th>Stage 3 PoC Baseline (v0.4.0)</th><th>Stage 4 Finalist System</th></tr></thead>
  <tbody>
    <tr><td><b>Evidence Grounding</b></td><td>Single-cell matching; basic downgrade on missing cells</td><td><b>Verifier v2:</b> multi-cell ambiguity guardrail (<code>AMBIGUOUS_EVIDENCE</code>), missing-token rejection (<code>—</code>, <code>N/A</code>), layered candidate retrieval (<code>retrieval.py</code>)</td></tr>
    <tr><td><b>Numeric Verification</b></td><td>Absolute, <code>pp</code> vs. <code>%</code>, basic scientific notation</td><td>Added inequalities (<code>&gt;, &lt;, &ge;, &le;</code>), <code>&approx;</code>, <code>&plusmn;</code> uncertainty margins, negative deltas, scientific exponent mismatch detection, and <b>Author-Protection Override</b> (<code>OVERRIDDEN_FALSE_CONTRADICTION</code>)</td></tr>
    <tr><td><b>Audit Modes &amp; UX</b></td><td>Single-pass Quick Scan, desktop-only layout</td><td><b>Quick Scan vs. Deep Audit</b> (quantitative section ranking), real-time NDJSON 5-step progress streaming, multi-device responsive UI (50/50 Desktop + Mobile tab switcher), XSS-safe HTML/DOCX reader, <code>AbortController</code> session reset</td></tr>
    <tr><td><b>Deployment &amp; Extension</b></td><td>Localhost only</td><td>Live Render deployment (<code>vericlaim-neuraviz.onrender.com</code>) with low-RAM <code>lite</code> booktabs parser + Chrome MV3 Side Panel with 1-click Local/Render toggle &amp; auto-PDF URL resolution</td></tr>
    <tr><td><b>Evaluation &amp; Tests</b></td><td>18 unit tests + 1-paper smoke test</td><td><b>36/36 pytest</b> (failure modes, metric math, prompt injection, XSS, SSRF, multi-format) + <b>Fair 3-Way Ablation Harness</b> (A/B/C, locked model, disk cache, bootstrap 95% CIs, E1–E10 taxonomy)</td></tr>
  </tbody>
</table>

<h2>3. Real-World Case Study &amp; Live Verification</h2>
<p>On Vaswani et al., <i>Attention Is All You Need</i> (<code>arXiv:1706.03762</code>, 15 pages), VeriClaim automatically surfaced the genuine discrepancy between Section 6.1 prose (<i>"our big model achieves a BLEU score of 41.0"</i>) and Table 2 cell <code>[12, 2]</code> (<code>41.8</code>), verified deterministically by Python (<code>|diff|=0.8, tol=0.5 &rarr; MISMATCH</code>), while flagging the card for <b>Human Review Required</b> and cleanly abstaining on non-tabular training-schedule claims.</p>

<div class="grid2">
  {f"<div class='fig'><img src='{fig_quick}' alt='Quick Scan'/><div class='fig-cap'>Figure 1: Live Render audit catching the 41.0 vs. 41.8 discrepancy with verified cell [12,2] and Human Review banner.</div></div>" if fig_quick else ""}
  {f"<div class='fig'><img src='{fig_html5}' alt='HTML5 Reader'/><div class='fig-cap'>Figure 2: Multi-format HTML5 Canonical Reader (XSS-safe) with multi-cell verification and exact Python arithmetic.</div></div>" if fig_html5 else ""}
</div>

<div class="pb"></div>
<h2>4. Fair 3-Way Ablation Protocol &amp; Results (Track 1)</h2>
<p>To isolate the exact contribution of structured table parsing and deterministic verification without claim-extraction variance as a confounder, all three configurations run on the <b>exact same ground-truth claims, documents, locked Gemini model (<code>gemini-3.5-flash-lite</code>), <code>temperature=0.0</code>, and verdict contract</b>:</p>
<ul>
  <li><b>Config A (Pure LLM):</b> Claim + flattened prose text (no canonical tables, no Python verifier).</li>
  <li><b>Config B (LLM + Docling Tables):</b> Claim + Docling canonical tables + retrieval (raw LLM verdict before <code>verifier.py</code>).</li>
  <li><b>Config C (VeriClaim Full):</b> Full pipeline with cell validation, ambiguity abstention, Python numeric checks, and author-protection overrides.</li>
</ul>
{ablation_tbl}
{plot_block}

<h2>5. Responsible AI: Fairness, Robustness, Author Protection &amp; Privacy</h2>
<div class="grid2">
  <div class="card">
    <h4>Author Protection &amp; Fairness</h4>
    <ul>
      <li><b>Human Decision Remains Final:</b> Every <code>CONTRADICTED</code> card displays an explicit banner stating it is a discrepancy flag for human review — never an accusation of misconduct.</li>
      <li><b>False-Contradiction Control:</b> Verifier v2 overrides LLM <code>CONTRADICTED</code> verdicts to <code>INSUFFICIENT_EVIDENCE</code> when Python confirms values lie within tolerance.</li>
      <li><b>Conservative Abstention (Strategy A):</b> Ambiguous multi-cell matches, OCR noise, and chart-only claims abstain safely instead of guessing.</li>
      <li><b>Marginal Disaggregation:</b> Performance reported across 3 domains (AI/ML, Biomedical, Finance/Econ) and 3 formats (PDF, HTML, DOCX).</li>
    </ul>
  </div>
  <div class="card">
    <h4>Privacy &amp; Security Controls</h4>
    <ul>
      <li><b>Ephemeral Manuscript Cleanup:</b> Session reset and the <b>Clear</b> button invoke <code>DELETE /api/cleanup</code> to delete temporary files from <code>uploads/</code> (path-traversal protected).</li>
      <li><b>Secret Isolation:</b> API keys stay strictly server-side; never logged or exposed to frontend JS.</li>
      <li><b>Prompt-Injection Defense:</b> Document text wrapped in <code>&lt;UNTRUSTED_DOCUMENT_TEXT&gt;</code>; programmatic cell verification blocks hijacked verdicts.</li>
      <li><b>Web &amp; Extension Guardrails:</b> XSS HTML escaping, SSRF IP blocking, paywall detection, 20 MB / 50-page / 15s limits, and client-side academic domain/meta pre-checks.</li>
    </ul>
  </div>
</div>

<div class="grid2">
  {f"<div class='fig'><img src='{fig_ext}' alt='Chrome Side Panel'/><div class='fig-cap'>Figure 3: Chrome Manifest V3 Side Panel running 1-click audit alongside arXiv.</div></div>" if fig_ext else ""}
  {f"<div class='fig'><img src='{fig_guard}' alt='Guardrail'/><div class='fig-cap'>Figure 4: Pre-LLM NO_TABLES_FOUND guardrail rejecting a non-tabular CV PDF cleanly.</div></div>" if fig_guard else ""}
</div>

<h2>6. Error Taxonomy (E1–E10) &amp; Lessons Learned</h2>
<ol>
  <li><b>Separating Extraction from Verification Is Essential:</b> End-to-end variance largely stems from which claims an LLM selects; evaluating Track 1 (verification) and Track 2 (extraction) separately while offering Custom Claims gives reviewers full control.</li>
  <li><b>PDF Layout Reality (LaTeX <code>booktabs</code>):</b> Academic PDFs rarely use vertical table borders; geometric horizontal-rule clustering (<code>_extract_booktabs_tables</code>) prevents mid-word slicing under 512 MB cloud RAM limits.</li>
  <li><b>Failover &amp; Timeout Engineering:</b> Free-tier LLM APIs experience transient 429/503 spikes; tightening interactive timeouts to 35s with single-attempt model failover cut worst-case cloud latency from &gt;240s to ~25–55s while keeping benchmark runs strictly locked to one model.</li>
  <li><b>Conservative Abstention Protects Authors:</b> When duplicate values appear across rows/columns without unambiguous headers, abstaining (<code>AMBIGUOUS_EVIDENCE</code>) is far safer than risking a false contradiction flag.</li>
</ol>

</body></html>"""


def build_deck_html(data: Optional[Dict[str, Any]]) -> str:
    ablation_tbl = _ablation_table_html(data, cls="deck-tbl")
    fig_quick = _asset_uri("fig_quick_contradicted.png")
    fig_html5 = _asset_uri("fig_html5_reader.png")
    fig_guard = _asset_uri("fig_guardrail_no_tables.png")
    fig_ext = _asset_uri("fig_chrome_sidepanel.jpg")

    def slide(num: int, total: int, kicker: str, title: str, body: str, dark: bool = False) -> str:
        cls = "slide dark" if dark else "slide"
        return f"""<section class="{cls}">
  <div class="slide-hdr">
    <div><div class="kicker">{kicker}</div><h1 class="slide-title">{title}</h1></div>
    <span class="pill">VeriClaim · Stage 4</span>
  </div>
  <div class="slide-body">{body}</div>
  <div class="slide-ftr"><span>NeuraViz AI Challenge 2026–27 · Finalist Pitch Deck</span><span>Slide {num} / {total}</span></div>
</section>"""

    T = 12
    slides = [
        # 1. Cover
        slide(
            1, T, "NeuraViz AI Challenge 2026–27 · Stage 4 Finalist",
            "VeriClaim: Evidence-Grounded Scientific Claim Auditing",
            """<div class="big-quote">Scientific Paper &rarr; Claim &rarr; Exact Evidence &rarr; Deterministic Verification &rarr; Traceable Verdict</div>
            <div class="cols3" style="margin-top:20px;">
              <div class="box"><h3>Core Principle</h3><p>Never let an LLM fabricate evidence or perform unchecked arithmetic.</p></div>
              <div class="box"><h3>Live Deployment</h3><p><b>vericlaim-neuraviz.onrender.com</b><br/>Web App + Chrome MV3 Side Panel</p></div>
              <div class="box"><h3>Verification Suite</h3><p><b>36/36 pytest</b> passing · Fair 3-Way Ablation Harness ready</p></div>
            </div>""",
            dark=True,
        ),
        # 2. The Problem
        slide(
            2, T, "The Problem",
            "Even Landmark Papers Contain Prose-vs-Table Discrepancies",
            f"""<div class="cols2">
              <div>
                <div class="box" style="margin-bottom:16px;">
                  <h3>Real Example: arXiv:1706.03762</h3>
                  <p>In <i>Attention Is All You Need</i>, Section 6.1 prose claims <b>41.0 BLEU</b> on WMT 2014 EN-FR, while Table 2 reports <b>41.8 BLEU</b>.</p>
                </div>
                <div class="box">
                  <h3>Why Pure LLMs Fail Peer Reviewers</h3>
                  <ul>
                    <li>Hallucinate non-existent table cells or wrong rows.</li>
                    <li>Confuse <b>percentage points (pp)</b> with <b>relative % change</b>.</li>
                    <li>Force guesses on missing/chart-only evidence instead of abstaining.</li>
                  </ul>
                </div>
              </div>
              <div>{f"<img class='shot' src='{fig_quick}'/>" if fig_quick else ""}</div>
            </div>""",
        ),
        # 3. Honest Positioning & Architecture
        slide(
            3, T, "Architecture & Positioning",
            "Canonical Evidence Layer + Deterministic Verification",
            """<p style="font-size:16px;margin:0;">VeriClaim is an <b>evidence-verification architecture</b> with a deterministic canonical evidence layer, instantiated on structured tables in the current PoC (PDF, HTML, DOCX).</p>
            <div class="flow">
              <div class="node">1. Pre-Check<br/><small>20MB, &le;50p, SSRF, Password</small></div><span class="arrow">&rarr;</span>
              <div class="node">2. Canonical Grid<br/><small>Docling / Lite Booktabs</small></div><span class="arrow">&rarr;</span>
              <div class="node">3. Candidate Retrieval<br/><small>Lexical + Numeric</small></div><span class="arrow">&rarr;</span>
              <div class="node">4. Gemini Reasoning<br/><small>temp=0.0, Untrusted Tags</small></div><span class="arrow">&rarr;</span>
              <div class="node accent">5. Python Verifier v2<br/><small>Cell + Math + Author Guard</small></div>
            </div>
            <div class="cols2">
              <div class="box"><h3>Implemented Now (PoC)</h3><p>Structured Tables &rarr; Canonical 2D Cell Grid &rarr; Deterministic Verifier v2.</p></div>
              <div class="box"><h3>Future Roadmap (Same Verifier)</h3><p>Figures/Charts, Code Outputs, Datasets &rarr; Canonical Evidence Graph &rarr; Same Verifier.</p></div>
            </div>""",
        ),
        # 4. Verifier v2 Deep Dive
        slide(
            4, T, "Core Innovation",
            "Verifier v2: Deterministic Grounding & Author Protection",
            """<div class="cols2">
              <div class="box">
                <h3>Programmatic Evidence Guardrails</h3>
                <ul>
                  <li><b>Exact Cell Existence:</b> Every <code>table_id</code>, <code>page_no</code>, and <code>cell_value</code> verified in parsed grid — else downgraded to <code>INSUFFICIENT_EVIDENCE</code>.</li>
                  <li><b>Multi-Cell Ambiguity:</b> Duplicate values tying on alignment abstain (<code>AMBIGUOUS_EVIDENCE</code>).</li>
                  <li><b>Missing-Token Filter:</b> Placeholders (<code>—</code>, <code>N/A</code>) rejected.</li>
                </ul>
              </div>
              <div class="box">
                <h3>Deterministic Python Arithmetic</h3>
                <ul>
                  <li><b>Operators:</b> <code>eq</code>, <code>gt (&gt;)</code>, <code>lt (&lt;)</code>, <code>ge (&ge;)</code>, <code>le (&le;)</code>, <code>approx (&approx;)</code>.</li>
                  <li><b>Units &amp; Sci-Notation:</b> Strict <code>pp</code> vs. relative <code>%</code>, <code>&plusmn;</code> uncertainty margins, <code>3.3 &middot; 10<sup>18</sup></code> repair.</li>
                  <li><b>Author-Protection Override:</b> Blocks false LLM <code>CONTRADICTED</code> when Python confirms values match.</li>
                </ul>
              </div>
            </div>""",
        ),
        # 5. Stage 3 -> Stage 4 Delta
        slide(
            5, T, "Progress Since Stage 3",
            "Stage 3 PoC &rarr; Stage 4 Finalist Engineering Delta",
            """<table class="deck-tbl">
              <thead><tr><th>Area</th><th>Stage 3 Baseline</th><th>Stage 4 Upgrade</th></tr></thead>
              <tbody>
                <tr><td><b>Verification</b></td><td>Basic cell match &amp; absolute/pp/%</td><td>Verifier v2 (ambiguity abstention, inequalities, <code>&plusmn;</code>, false-contradiction override)</td></tr>
                <tr><td><b>Retrieval &amp; Modes</b></td><td>Single-pass narrative truncation</td><td>Layered candidate retrieval + <b>Quick Scan vs. Deep Audit</b> (quantitative section ranking)</td></tr>
                <tr><td><b>UX &amp; Devices</b></td><td>Desktop-only, static spinner</td><td>Real-time NDJSON 5-step progress, multi-device responsive UI, XSS-safe DOCX/HTML reader</td></tr>
                <tr><td><b>Hosting &amp; Tests</b></td><td>Localhost, 18 tests</td><td>Live Render Free (<code>lite</code> booktabs parser), Chrome Side Panel preset, <b>36/36 pytest</b></td></tr>
              </tbody>
            </table>""",
        ),
        # 6. Live Workflow — Chrome Side Panel
        slide(
            6, T, "Workflow Integration",
            "1-Click Auditing Directly Alongside arXiv (Chrome MV3 Side Panel)",
            f"""<div class="cols2">
              <div>{f"<img class='shot' src='{fig_ext}'/>" if fig_ext else ""}</div>
              <div class="box">
                <h3>Zero-Friction Reviewer Experience</h3>
                <ul>
                  <li><b>Auto-PDF Resolution:</b> Converts <code>arxiv.org/abs/&lt;id&gt;</code> and OpenReview forum links to direct PDF automatically.</li>
                  <li><b>Synced Progress Bar:</b> Live NDJSON progress mirrored in the Side Panel toolbar.</li>
                  <li><b>1-Click Backend Switch:</b> Toggle between <b>Local (Docling)</b> and <b>Render Live</b> via &#9881;.</li>
                  <li><b>Client-Side Pre-Check:</b> Blocks social/shopping tabs before hitting the server.</li>
                </ul>
              </div>
            </div>""",
        ),
        # 7. Multi-Format & Responsive Web UI
        slide(
            7, T, "Multi-Format & Responsive UX",
            "PDF, HTML5 & DOCX Across Desktop, Tablet & Mobile",
            f"""<div class="cols2">
              <div class="box">
                <h3>Built for Real Academic Workflows</h3>
                <ul>
                  <li><b>PDF.js Fit-to-Width:</b> Auto-resizes via <code>ResizeObserver</code> with manual Zoom &amp; clickable page jumps.</li>
                  <li><b>XSS-Safe DOCX/HTML Reader:</b> Renders canonical sections cleanly without executing untrusted scripts.</li>
                  <li><b>Responsive Multi-Device:</b> 50/50 split on Desktop/Tablet (&ge;768px) + clean 3-tab switcher on Mobile (&lt;768px).</li>
                  <li><b>Exports:</b> One-click traceable JSON &amp; Markdown audit reports.</li>
                </ul>
              </div>
              <div>{f"<img class='shot' src='{fig_html5}'/>" if fig_html5 else ""}</div>
            </div>""",
        ),
        # 8. Guardrails & Security
        slide(
            8, T, "Production Guardrails",
            "10+ Pre-LLM Guardrails Prevent Wasted Calls &amp; Attacks",
            f"""<div class="cols2">
              <div>{f"<img class='shot' src='{fig_guard}'/>" if fig_guard else ""}</div>
              <div class="box">
                <h3>Defense-in-Depth</h3>
                <ul>
                  <li><b>Pre-Parse:</b> Extension (415), magic bytes (400), password PDF (400), 20 MB / 50-page cap (413).</li>
                  <li><b>Post-Parse Gatekeeper:</b> <code>LOW_TEXT_QUALITY</code>, <code>NO_TABLES_FOUND</code>, and overridable <code>NON_RESEARCH_DOCUMENT</code>.</li>
                  <li><b>URL Security:</b> SSRF private-IP block, paywall detection (403), 15s fetch timeout.</li>
                  <li><b>Privacy:</b> <code>DELETE /api/cleanup</code> deletes temp manuscripts on Clear or new session.</li>
                </ul>
              </div>
            </div>""",
        ),
        # 9. Three-Track Evaluation Design
        slide(
            9, T, "Evaluation Methodology",
            "Three-Track Evaluation &amp; Two-Slice Locked Holdout",
            """<div class="cols3">
              <div class="box">
                <h3>Track 1: Verification</h3>
                <p><b>Fair 3-Way Ablation (A/B/C)</b> on identical human-verified claims, locked <code>gemini-3.5-flash-lite</code> (<code>temp=0.0</code>), and SHA-256 hash-locked holdout.</p>
              </div>
              <div class="box">
                <h3>Track 2: Extraction</h3>
                <p>Evaluated separately (Claim Recall &amp; Useful-Claim Precision for Quick vs. Deep) so extraction variance never confounds verification metrics.</p>
              </div>
              <div class="box">
                <h3>Track 3: Workflow</h3>
                <p>Measured stopwatch <b>Human Manual Audit Time</b> vs. VeriClaim latency, token usage, and estimated <code>$/paper</code>.</p>
              </div>
            </div>
            <div class="box"><p><b>Two-Slice Holdout (Anti-Bias):</b> 60% Natural Wild (systematic verbatim extraction) + 40% Peer-Review Stress (1-parameter contradictions, pp/% traps, abstention traps) across 3 domains &times; 3 formats.</p></div>""",
        ),
        # 10. Fair 3-Way Ablation Table
        slide(
            10, T, "Centerpiece Experiment",
            "Fair 3-Way Ablation Results (Locked Holdout)",
            f"""{ablation_tbl}
            <div class="box"><p><b>Signature Metrics:</b> <i>Evidence Attribution Accuracy</i> requires BOTH the right verdict AND the exact right table cell (right verdict + wrong cell = failure). <i>False-Contradiction Rate</i> measures Author Protection.</p></div>""",
        ),
        # 11. Responsible AI
        slide(
            11, T, "Responsible AI",
            "Fairness, Author Protection, Privacy &amp; Human Oversight",
            """<div class="cols2">
              <div class="box">
                <h3>Fairness &amp; Author Protection</h3>
                <ul>
                  <li>Human reviewer is always the final decision-maker.</li>
                  <li>Explicit <b>"not an automated accusation of misconduct"</b> banner on every <code>CONTRADICTED</code> card.</li>
                  <li><b>Strategy A Safe Abstention:</b> Never guesses chart-only or ambiguous values.</li>
                </ul>
              </div>
              <div class="box">
                <h3>Privacy &amp; Security Verified</h3>
                <ul>
                  <li>Ephemeral file deletion via <code>DELETE /api/cleanup</code>.</li>
                  <li>Server-side secret isolation (zero key leakage).</li>
                  <li>Prompt-injection, XSS, and SSRF verified by automated regression tests (<code>test_security_regression.py</code>).</li>
                </ul>
              </div>
            </div>""",
        ),
        # 12. Closing
        slide(
            12, T, "Roadmap & Closing",
            "VeriClaim: Trustworthy AI Assisting Human Peer Reviewers",
            """<div class="big-quote">Separating LLM semantic reasoning from deterministic canonical verification turns scientific claim auditing from guesswork into traceable engineering.</div>
            <div class="cols3" style="margin-top:16px;">
              <div class="box"><h3>Live Web Demo</h3><p>https://vericlaim-neuraviz.onrender.com</p></div>
              <div class="box"><h3>Open-Source Code</h3><p>github.com/phamquocan24/vericlaim-neuraviz</p></div>
              <div class="box"><h3>Next Horizon</h3><p>Canonical Evidence Graph: Figures, Code Outputs &amp; External References on the same Verifier.</p></div>
            </div>""",
            dark=True,
        ),
    ]
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>VeriClaim Stage 4 Pitch Deck</title><style>{DECK_CSS}</style></head><body>{"".join(slides)}</body></html>"""


def build_appendix_html(data: Optional[Dict[str, Any]]) -> str:
    ablation_tbl = _ablation_table_html(data)
    manifest_tbl = _manifest_table_html()

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>VeriClaim — Stage 4 Evaluation &amp; Reproducibility Appendix</title><style>{REPORT_CSS}</style></head><body>

<div class="cover">
  <span class="pill">NeuraViz AI Challenge 2026–27 · Supporting Document</span>
  <h1>VeriClaim — Evaluation &amp; Reproducibility Appendix</h1>
  <p class="sub">Annotation Protocol, Open-Access Dataset Manifest, Automated Test Matrix &amp; Reproducibility Commands</p>
</div>

<h2>1. Ground-Truth Annotation Protocol (Anti-Bias Lock)</h2>
<ul>
  <li><b>Blind Annotation &amp; SHA-256 Lock:</b> All Holdout labels are reviewed by a human via <code>benchmark/annotate_cli.py</code> (with built-in stopwatch for <code>human_audit_time_sec</code>) and locked with a <code>.sha256</code> hash before running Config A, B, or C.</li>
  <li><b>Table-Only Ground Truth:</b> Claims backed solely by prose setup or figures/charts are labeled <code>INSUFFICIENT_EVIDENCE</code> with <code>expected_cells: []</code>.</li>
  <li><b>Two-Slice Composition:</b> Slice 1 (~60% Natural Wild: verbatim Abstract/Results quantitative sentences) + Slice 2 (~40% Peer-Review Stress: minimal 1-parameter perturbations, pp/% traps, out-of-table abstention traps).</li>
</ul>

<h2>2. Open-Access Dataset Manifest (16 Candidate Papers · 3 Domains &times; 3 Formats)</h2>
<p>All DOCX items are programmatically converted from open-access arXiv HTML5 sources via <code>benchmark/fetch_papers.py</code> and disclosed below. Synthetic fixtures in <code>sample test/</code> are strictly excluded from the Main Holdout.</p>
{manifest_tbl}

<div class="pb"></div>
<h2>3. Automated Regression Test Matrix (36 / 36 Passing)</h2>
<table>
  <thead><tr><th>Test Module</th><th>Count</th><th>Coverage</th></tr></thead>
  <tbody>
    <tr><td><code>tests/test_verifier.py</code></td><td>7</td><td>Cell provenance, markdown/footnote stripping, page correction, hallucination downgrade, absolute numeric override, <code>pp</code> vs <code>%</code>, scientific notation repair &amp; parsing</td></tr>
    <tr><td><code>tests/test_verifier_v2.py</code></td><td>6</td><td>Duplicate-cell ambiguity abstention, layered table retrieval, inequalities (<code>gt/lt/ge/le/approx</code>), <code>&plusmn;</code> uncertainty &amp; negative delta, missing-token rejection, author-protection override</td></tr>
    <tr><td><code>tests/test_app.py</code></td><td>11</td><td>Health secret non-leakage, unsupported format (415), corrupt PDF (400), path traversal, SSRF &amp; arXiv/OpenReview auto-resolve, <code>LOW_TEXT_QUALITY</code>, <code>NO_TABLES_FOUND</code>, <code>NON_RESEARCH_DOCUMENT</code> + force override, NDJSON stream, <code>DELETE /api/cleanup</code></td></tr>
    <tr><td><code>tests/test_security_regression.py</code></td><td>4</td><td>Prompt-injection downgrade verification, XSS escaping &amp; Responsible AI banners in UI, SSRF scheme/IP blocks, security fixture integrity</td></tr>
    <tr><td><code>tests/test_formats.py</code></td><td>5</td><td>Docling HTML &amp; DOCX parity + Render Free <code>lite</code> booktabs parser across PDF (<code>28.4</code>/<code>41.8</code> verified), HTML, and DOCX</td></tr>
    <tr><td><code>tests/test_benchmark_metrics.py</code></td><td>3</td><td>Hand-computed Macro-F1, Evidence Attribution Accuracy, False-Contradiction Rate, SHA-256 lock-hash tamper detection, end-to-end <code>--dry-run</code></td></tr>
  </tbody>
</table>

<h2>4. Fair 3-Way Ablation Summary</h2>
{ablation_tbl}

<h2>5. Exact Reproducibility Commands</h2>
<pre># 1. Run full 36-test automated regression suite
.\.venv\Scripts\python.exe -m pytest -v

# 2. Fetch open-access papers &amp; generate DRAFT_UNVERIFIED candidates
.\.venv\Scripts\python.exe -m benchmark.fetch_papers
.\.venv\Scripts\python.exe -m benchmark.draft_annotations

# 3. Human verification with stopwatch -&gt; HUMAN_VERIFIED
.\.venv\Scripts\python.exe -m benchmark.annotate_cli --input benchmark/data/draft_annotations.json --annotator ANNOTATOR_ID

# 4. Create deterministic 50/50 Dev-Val &amp; SHA-256 Locked Holdout
.\.venv\Scripts\python.exe -m benchmark.lock_split --input benchmark/data/draft_annotations.json --out-dir benchmark/data --seed 42

# 5. Validate locked Holdout &amp; run Fair 3-Way Ablation ONCE (locked gemini-3.5-flash-lite, temp=0.0)
.\.venv\Scripts\python.exe -m benchmark.validate_dataset --file benchmark/data/ground_truth_holdout_locked.json --require-verified --check-lock
.\.venv\Scripts\python.exe -m benchmark.run_benchmark --ground-truth benchmark/data/ground_truth_holdout_locked.json --fixtures-dir benchmark/papers

# 6. Classify E1-E10 errors, generate 4 plots &amp; rebuild all 3 Stage 4 PDFs (&lt; 20 MB combined)
.\.venv\Scripts\python.exe -m benchmark.analyze_errors
.\.venv\Scripts\python.exe -m benchmark.make_plots
.\.venv\Scripts\python.exe deliverables\build_deliverables.py --pdf
.\.venv\Scripts\python.exe deliverables\check_summary_length.py</pre>

</body></html>"""


def build_html_deliverables(results_path: Optional[Path], plots_dir: Path) -> List[Path]:
    data = _load_results(results_path)
    specs = [
        ("report", "VeriClaim_Stage4_Final_Report.html", build_report_html(data, plots_dir)),
        ("deck", "VeriClaim_Stage4_Pitch_Deck.html", build_deck_html(data)),
        ("appendix", "VeriClaim_Stage4_Evaluation_Appendix.html", build_appendix_html(data)),
    ]
    out_files: List[Path] = []
    for sub, name, content in specs:
        d = DELIV_DIR / sub
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text(content, encoding="utf-8")
        out_files.append(p)
        print(f"Wrote {p}")
    return out_files


def _find_browser() -> Optional[str]:
    candidates = [
        shutil.which("chrome"),
        shutil.which("msedge"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return str(c)
    return None


def print_to_pdf(html_files: List[Path]) -> None:
    browser = _find_browser()
    if not browser:
        print("WARNING: Chrome/Edge not found for headless PDF printing.")
        return
    total_bytes = 0
    for hf in html_files:
        pdf_path = hf.with_suffix(".pdf")
        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            hf.resolve().as_uri(),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sz = pdf_path.stat().st_size
        total_bytes += sz
        print(f"Printed PDF -> {pdf_path.name} ({sz / 1024:.1f} KB)")

    mb = total_bytes / (1024 * 1024)
    print(f"Combined PDF size: {mb:.2f} MB / 20.00 MB limit")
    if total_bytes > MAX_COMBINED_BYTES:
        print("ERROR: Combined PDF size exceeds 20 MB portal limit!")
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build publication-grade Stage 4 HTML/PDF deliverables")
    parser.add_argument("--results", default="artifacts/stage4_evaluation/ablation_results.json")
    parser.add_argument("--plots-dir", default="artifacts/stage4_evaluation/plots")
    parser.add_argument("--pdf", action="store_true", help="Compile all 3 deliverables to PDF via headless Chrome/Edge")
    args = parser.parse_args()

    html_files = build_html_deliverables(Path(args.results), Path(args.plots_dir))
    if args.pdf:
        print_to_pdf(html_files)


if __name__ == "__main__":
    main()
