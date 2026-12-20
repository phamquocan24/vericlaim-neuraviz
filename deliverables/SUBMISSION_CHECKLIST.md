# NeuraViz AI Challenge 2026–27 — Stage 4 Submission Checklist

**Internal Target Date:** 28 January 2027 · **Official Deadline:** 31 January 2027  
**Live Hosted Demo:** https://vericlaim-neuraviz.onrender.com  
**GitHub Repository:** https://github.com/phamquocan24/vericlaim-neuraviz  
**Locked Benchmark Model:** `gemini-3.1-flash-lite` (`temperature=0.0`, `BENCHMARK_MODE=True`, `Verifier v2.1`)

| Portal Requirement | Limit / Rule | Local Artifact | Status |
| :--- | :--- | :--- | :--- |
| **1. Final Summary** *(Required)* | ≤ 5,000 characters | `deliverables/final_summary.md` (`check_summary_length.py`) | Verified (`<= 5,000` chars, synced with Verifier v2.1 Holdout & Stress Set results) |
| **2. Document 1 — Final Technical Report** *(Required)* | PDF (part of 3 files, < 20 MB total) | `deliverables/report/VeriClaim_Stage4_Final_Report.pdf` | Compiled locally with SVG architecture, 5 300-DPI plots, Confusion Matrix & E1–E10 log |
| **3. Document 2 — Pitch Deck** *(Required)* | 12 slides exported as 16:9 PDF | `deliverables/deck/VeriClaim_Stage4_Pitch_Deck.pdf` | Compiled locally (12 landscape slides, Working Finalist PoC, unclipped footers) |
| **4. Document 3 — Evaluation & Reproducibility Appendix** *(Required)* | PDF | `deliverables/appendix/VeriClaim_Stage4_Evaluation_Appendix.pdf` | Compiled locally (22-paper Manifest + Full Confusion Matrices + Complete E1–E10 Log + 87-Test Matrix + CLI reproduction) |
| **5. Demo Video Link** *(High Leverage)* | 3–4 min 1080p (YouTube Unlisted + Drive backup) | `deliverables/demo_video_script.md` + `deliverables/demo_subtitles.srt` | Updated script & `.srt` synced with `[11,2]`, `N=113` (`95.8%` tabular / `96.5%` overall attribution, `94.3%` Macro-F1, `0.0%` FCR, `0.0% Accepted Hallucinated Evidence`), `N=36` Stress Set (`85.5%` Macro-F1, `10.5%` FCR), `0.88s` / `3.4ms` / `$0.0014`, and `87/87` pytest |
| **6. Locked Two-Tier Benchmark & GT Audit** | `0` GT audit errors + `.sha256` lock + fresh `--no-cache` runs | `ground_truth_holdout_locked.json` (`N=113`) + `challenge_set_verifier_stress.json` (`N=36`) | Completed & verified on `gemini-3.1-flash-lite` (`ERRORS: 0`, `VALIDATION PASSED`, Dev-First calibrated live artifacts saved) |
| **7. Automated Quality & Security Suite** | All tests passing, zero secrets committed | `pytest -v` (`87/87` tests), `.gitignore`, `.dockerignore` | Verified `87/87` passing & secret-free |
| **8. Local Review & Optional User-Initiated Git Push** | Review local changes before pushing to GitHub / Render | `git status` / user-approved `git push origin main` | Kept local & unpushed for user review (automated click timing excluded by methodological design) |
