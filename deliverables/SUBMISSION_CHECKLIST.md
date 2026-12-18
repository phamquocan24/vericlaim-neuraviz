# NeuraViz AI Challenge 2026–27 — Stage 4 Submission Checklist

**Internal Target Date:** 28 January 2027 · **Official Deadline:** 31 January 2027  
**Live Hosted Demo:** https://vericlaim-neuraviz.onrender.com  
**GitHub Repository:** https://github.com/phamquocan24/vericlaim-neuraviz

| Portal Requirement | Limit / Rule | Local Artifact | Status |
| :--- | :--- | :--- | :--- |
| **1. Final Summary** *(Required)* | ≤ 5,000 characters | `deliverables/final_summary.md` (`check_summary_length.py`) | Ready (4,654 / 5,000 chars; auto-update Holdout numbers after locked run) |
| **2. Document 1 — Final Technical Report** *(Required)* | PDF (part of 3 files, < 20 MB total) | `deliverables/report/VeriClaim_Stage4_Final_Report.pdf` | Compiled & formatted (auto-fills metrics on rebuild after locked run) |
| **3. Document 2 — Pitch Deck** *(Required)* | 12 slides exported as 16:9 PDF | `deliverables/deck/VeriClaim_Stage4_Pitch_Deck.pdf` | Compiled & formatted (12 landscape slides + live screenshots) |
| **4. Document 3 — Evaluation & Reproducibility Appendix** *(Required)* | PDF | `deliverables/appendix/VeriClaim_Stage4_Evaluation_Appendix.pdf` | Compiled & formatted (Manifest + 36-Test Matrix + CLI commands) |
| **5. Demo Video Link** *(High Leverage)* | 3–4 min 1080p (YouTube Unlisted + Drive backup) | `deliverables/demo_video_script.md` + `deliverables/demo_subtitles.srt` | Script & `.srt` subtitles ready; **record & upload video** |
| **6. Human-Verified Locked Holdout & Fair 3-Way Ablation** | Blind human verification + `.sha256` lock + single run | `benchmark/fetch_papers.py` → `draft_annotations.py` → `annotate_cli.py` → `lock_split.py` → `run_benchmark.py` | Tooling & dry-run verified; **complete human annotation & locked run** |
| **7. Automated Quality & Security Suite** | All tests passing, zero secrets committed | `pytest -v` (`38/38` tests), `.gitignore` | Verified passing & secret-free |
| **8. Final Git Tag** | `stage4-final` | `git tag stage4-final && git push origin --tags` | Run right after locked Holdout & final PDF rebuild |
