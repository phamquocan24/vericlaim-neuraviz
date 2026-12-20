"""Pydantic schemas for Stage 4 Two-Slice Holdout & Challenge Set ground-truth datasets."""

from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from schemas import Verdict

AnnotationStatus = Literal["DRAFT_UNVERIFIED", "HUMAN_VERIFIED"]
SliceType = Literal["natural_wild", "audit_stress", "challenge_set"]
DomainType = Literal["AI_ML", "Biomedical", "Finance_Economics"]
FormatType = Literal["pdf", "html", "docx"]


class ExpectedCell(BaseModel):
    table_id: str
    page_no: int = 1
    row_label: str = ""
    col_label: str = ""
    cell_value: str


class BenchmarkClaim(BaseModel):
    claim_id: str
    claim_text: str
    section: str = "Results"
    slice: SliceType = "natural_wild"
    sub_slice: str = "1A_natural_supported"
    error_trap_type: str = "none"
    expected_verdict: Verdict
    expected_cells: List[ExpectedCell] = Field(default_factory=list)
    rationale: str = ""
    human_audit_time_sec: Optional[float] = Field(None, ge=0.0)
    annotation_status: AnnotationStatus = "DRAFT_UNVERIFIED"
    annotator: Optional[str] = None
    verified_at: Optional[str] = None


class BenchmarkDocument(BaseModel):
    document_id: str
    filename: str
    domain: DomainType
    format: FormatType
    layout_complexity: str = "standard"
    num_pages: int = 1
    source_url: Optional[str] = None
    license: Optional[str] = None
    conversion_note: Optional[str] = None
    claims: List[BenchmarkClaim] = Field(default_factory=list)


class BenchmarkDataset(BaseModel):
    benchmark_version: str = "stage4_v1.0"
    split: Literal["dev_val", "holdout_locked", "challenge_set", "draft"] = "draft"
    locked_date: Optional[str] = None
    locked_model_target: str = "gemini-3.1-flash-lite"
    documents: List[BenchmarkDocument] = Field(default_factory=list)
