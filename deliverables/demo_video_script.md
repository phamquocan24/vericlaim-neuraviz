# VeriClaim Stage 4 — 3–4 Minute Demo Video Script & Shot List

- **Target Length:** 3:30 – 3:50 (1080p, 30 fps, English narration + subtitles)
- **Hosting:** YouTube Unlisted + Google Drive public view backup
- **Pre-recording Checklist:**
  1. Start local server: `.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000`
  2. Pre-warm Docling cache on `attention_1706_03762.pdf` so parsing finishes in `< 0.1s` during recording.
  3. Confirm no API keys, terminal secrets, or personal bookmarks are visible.

---

## Shot-by-Shot Storyboard

| Time | Visual / Screen Action | Narration (Voiceover) |
| :--- | :--- | :--- |
| **0:00 – 0:30** | **Hook (arXiv:1706.03762):** Show Section 6.1 of *Attention Is All You Need* (`41.0 BLEU`) side-by-side with Table 2 (`41.8`). | *"Even one of the most cited papers in AI history — Attention Is All You Need — has a numeric discrepancy between its prose and its results table: Section 6.1 says 41.0 BLEU while Table 2 reports 41.8. Peer reviewers check hundreds of numbers like this by hand, while pure LLMs frequently hallucinate cells or miscalculate percentage points."* |
| **0:30 – 1:15** | **Chrome Side Panel 1-Click Audit:** Open `https://arxiv.org/abs/1706.03762`, click the VeriClaim icon, highlight **Auto-PDF** badge, click **Scan Current Paper**. Show live 5-step NDJSON progress bar completing. | *"VeriClaim is an evidence-verification architecture with a deterministic canonical evidence layer. Directly alongside arXiv, one click auto-resolves the abstract to PDF, parses every table into a cell-level canonical grid with Docling, and streams real-time audit progress."* |
| **1:15 – 2:05** | **Claim → Evidence → Verdict Walkthrough:** Click a `SUPPORTED` card (PDF jumps to Page 8, shows `VERIFIED [11,1] = 28.4` and Python Delta check `+2.04 pp > 2.0`), then click the `CONTRADICTED` card (`41.0` vs `41.8`, highlight **Human Review Required** banner), then show an `INSUFFICIENT_EVIDENCE` card. | *"Every verdict is traceable to verified table coordinates. Python — not the LLM — performs exact arithmetic for absolute values, percentage points versus relative percentages, inequalities, and scientific notation. On the 41.0 claim, VeriClaim flags a discrepancy for human review — never accusing misconduct — and cleanly abstains when evidence isn't in a table."* |
| **2:05 – 2:45** | **Multi-Format & Guardrails:** Switch to Web UI (`http://127.0.0.1:8000`). Show Quick Scan vs Deep Audit toggle, upload a `.docx` or `.html` paper (showing XSS-safe Canonical Document Reader + Parsed Tables), then show a guardrail blocking `youtube.com` in the extension and clicking **Clear** (`DELETE /api/cleanup`). | *"VeriClaim supports PDF, HTML, and DOCX with an XSS-safe reader, Quick Scan and Deep Audit modes, SSRF and paywall guardrails, and one-click session cleanup that deletes temporary manuscripts from disk."* |
| **2:45 – 3:35** | **Fair 3-Way Ablation Results:** Display `plot1_ablation_metrics.png` and `plot2_false_contradiction.png` (from locked Holdout). Highlight Evidence Attribution Accuracy and False-Contradiction Rate ↓. | *"To prove where deterministic verification beats raw LLMs, we ran a Fair 3-Way Ablation on our locked, human-verified Two-Slice Holdout using the exact same claims, documents, and locked Gemini model. Separating LLM reasoning from deterministic cell and numeric verification boosts Evidence Attribution Accuracy while driving down hallucinated evidence and false contradictions."* |
| **3:35 – 3:45** | **Closing Card:** VeriClaim logo + core thesis (`Claim → Exact Evidence → Deterministic Verification → Traceable Verdict`). | *"VeriClaim: trustworthy, transparent scientific auditing built to assist — never replace — human reviewers."* |
