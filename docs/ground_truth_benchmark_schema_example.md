{
  "benchmark_version": "stage4_v1.0",
  "split": "holdout_locked",
  "locked_date": "2026-12-31",
  "locked_model_target": "gemini-3.5-flash-lite",
  "documents": [
    {
      "document_id": "arxiv_1706_03762",
      "filename": "attention_1706_03762.pdf",
      "domain": "AI_ML",
      "format": "pdf",
      "layout_complexity": "two_column_multi_header",
      "num_pages": 15,
      "claims": [
        {
          "claim_id": "ATTN_H01",
          "claim_text": "Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles, by over 2 BLEU.",
          "section": "Abstract",
          "slice": "natural_wild",
          "sub_slice": "1A_natural_supported",
          "error_trap_type": "inequality_delta_pp",
          "expected_verdict": "SUPPORTED",
          "expected_cells": [
            {
              "table_id": "Table 2",
              "page_no": 8,
              "row_label": "Transformer (big)",
              "col_label": "BLEU / EN-DE",
              "cell_value": "28.4"
            },
            {
              "table_id": "Table 2",
              "page_no": 8,
              "row_label": "ConvS2S Ensemble [9]",
              "col_label": "BLEU / EN-DE",
              "cell_value": "26.36"
            }
          ],
          "rationale": "Table 2 shows 28.4 - 26.36 = +2.04 BLEU (> 2.0).",
          "human_audit_time_sec": 38.5
        },
        {
          "claim_id": "ATTN_H02",
          "claim_text": "On the WMT 2014 English-to-French translation task, our big model achieves a BLEU score of 41.0, outperforming all of the previously published single models.",
          "section": "6.1 Machine Translation",
          "slice": "natural_wild",
          "sub_slice": "2A_subtle_contradiction",
          "error_trap_type": "real_paper_discrepancy",
          "expected_verdict": "CONTRADICTED",
          "expected_cells": [
            {
              "table_id": "Table 2",
              "page_no": 8,
              "row_label": "Transformer (big)",
              "col_label": "BLEU / EN-FR",
              "cell_value": "41.8"
            }
          ],
          "rationale": "Genuine discrepancy in arXiv:1706.03762: prose says 41.0 while Table 2 cell [11,2] reports 41.8.",
          "human_audit_time_sec": 44.0
        },
        {
          "claim_id": "ATTN_H03",
          "claim_text": "Transformer (big) consumes 420 kWh of electricity during training on WMT 2014.",
          "section": "Synthetic Stress",
          "slice": "audit_stress",
          "sub_slice": "2C_out_of_table_abstention",
          "error_trap_type": "missing_metric",
          "expected_verdict": "INSUFFICIENT_EVIDENCE",
          "expected_cells": [],
          "rationale": "Paper reports FLOPs and GPU-days, never kWh electricity.",
          "human_audit_time_sec": 29.0
        }
      ]
    }
  ]
}