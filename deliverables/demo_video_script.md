# VeriClaim Stage 4 — 3–4 Minute Demo Video Script & Shot List

- **Target Length:** 3:00 – 3:45 (1080p, 30 fps, English narration + subtitles)
- **Locked Benchmark & Demo Model:** `gemini-3.1-flash-lite` (`temperature=0.0`, `Verifier v2.1`)
- **YouTube Demo Link:** https://youtu.be/p83dqbNf6ZU
- **Google Drive Backup Link:** https://drive.google.com/file/d/1R19DH6wcpjj0bvS03Jj0kQnTRYTz7x7o/view?usp=sharing
- **Pre-recording Checklist:**
  1. Start local server: `.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000`
  2. Confirm `precomputed_canonical/` is present so *Attention Is All You Need* (`arXiv:1706.03762`) resolves 4/4 tables in `< 0.02s`.
  3. Confirm no API keys, terminal secrets, or personal bookmarks are visible.

---

## Shot-by-Shot Storyboard

| Time | Visual / Screen Action | Narration (Voiceover) |
| :--- | :--- | :--- |
| **0:00 – 0:25** | **Problem Hook (`arXiv:1706.03762`):** Show Section 6.1 of *Attention Is All You Need* (`41.0 BLEU`) side-by-side with Table 2 (`41.8`). | *"A landmark scientific paper can claim 41.0 BLEU in prose while its own experimental table reports 41.8. Peer reviewers check hundreds of numbers like this by hand — while pure LLMs hallucinate table cells in nearly 16% of claims and confuse percentage points with relative percentages."* |
| **0:25 – 1:05** | **1-Click Chrome Side Panel:** Open `https://arxiv.org/abs/1706.03762`, click the VeriClaim icon, highlight **Auto-PDF** badge and `Model: gemini-3.1-flash-lite`, click **Scan Current Paper**, and show the 5-step NDJSON progress bar completing. | *"VeriClaim separates neural claim understanding from deterministic programmatic verification. Directly alongside arXiv in Chrome's Side Panel, one click resolves the abstract to PDF, reconstructs a 2D canonical cell grid, and streams real-time verification."* |
| **1:05 – 1:50** | **Exact Cell Highlight & Author Protection:** Click **Inspect Table** on the `CONTRADICTED` card (`41.0 vs 41.8`) — table scrolls to and highlights cell `[11,2]` (`[11, 2] = 41.8`) in rose; point to the **Human Review Required** banner; then click **Inspect Table** on `92.7 F1` (`SUPPORTED`, Table 4 `[10, 2]` highlighted in emerald). | *"Clicking Inspect Table scrolls directly to verified cell [11,2] = 41.8. Deterministic Python Verifier v2.1 — not the LLM — computes the mismatch in 3.4ms (0.88s full verification per claim, $0.0014 per paper), flags the card for Human Review rather than accusing misconduct, and verifies Table 4's 92.7 F1 score in emerald."* |
| **1:50 – 2:25** | **Abstention, Multi-Format & Guardrails:** Show an `INSUFFICIENT_EVIDENCE` card (Strategy A abstention), switch to an arXiv HTML5 manuscript in the XSS-safe Canonical Reader (LaTeXML equation tables stripped cleanly), show the `NO_TABLES_FOUND` pre-LLM guardrail (`87/87` automated safeguard tests passing), and click **Clear** (`DELETE /api/cleanup`). | *"When evidence lives outside tables or across ambiguous duplicate cells, VeriClaim safely abstains instead of guessing. Backed by 87/87 passing safeguard tests, it supports PDF, HTML5, and DOCX with 10+ pre-LLM guardrails and one-click manuscript deletion."* |
| **2:25 – 3:20** | **Two-Tier Benchmark Results (`plot1` & `plot5`):** Display `plot1_ablation_metrics.png` (`N=113` Locked Holdout) and `plot5_verifier_stress.png` (`N=36` Verifier Stress Set) on `gemini-3.1-flash-lite`. | *"On our SHA-256 locked N=113 Holdout across 22 open-access papers, VeriClaim raises Tabular Cell Attribution from 20.8% to 95.8% (96.5% overall attribution, 94.3% Verdict Macro-F1), holds False-Contradiction Rate at 0.0%, and achieves 0.0% Accepted Hallucinated Evidence. And on our N=36 Verifier Safety Stress Set, deterministic Python verification boosts Evidence Attribution from 44.4% to 86.1% and Macro-F1 from 60.9% to 85.5%, while cutting False-Contradiction Rate from 31.6% down to 10.5%."* |
| **3:20 – 3:40** | **Closing Card:** VeriClaim architecture SVG + live demo link `vericlaim-neuraviz.onrender.com`. | *"VeriClaim lets the LLM reason — but never lets the LLM define its own evidence. LLM reasons, Python verifies, and humans decide."* |
