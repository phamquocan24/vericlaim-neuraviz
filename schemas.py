"""Canonical document, claim, evidence, and audit schemas for VeriClaim Stage 4."""

from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

Verdict = Literal[
    "SUPPORTED",
    "CONTRADICTED",
    "WEAKLY_SUPPORTED",
    "INSUFFICIENT_EVIDENCE",
]

ValidationStatus = Literal[
    "VERIFIED",
    "DOWNGRADED_UNVERIFIED_EVIDENCE",
    "AMBIGUOUS_EVIDENCE",
    "OVERRIDDEN_NUMERIC_MISMATCH",
    "OVERRIDDEN_FALSE_CONTRADICTION",
    "NO_EVIDENCE_CLAIMED",
]

NumericComparisonType = Literal[
    "absolute",
    "percentage_points",
    "relative_percent",
    "none",
]

NumericOperator = Literal["eq", "gt", "lt", "ge", "le", "approx"]

AuditMode = Literal["quick", "deep", "custom"]


# --- 1. Canonical Document & Table Provenance Schemas ---


class BBox(BaseModel):
    l: float
    t: float
    r: float
    b: float


class TableCell(BaseModel):
    row_idx: int
    col_idx: int
    row_label: str = ""
    col_label: str = ""
    text: str = ""
    is_column_header: bool = False
    is_row_header: bool = False
    bbox: Optional[BBox] = None


class CanonicalTable(BaseModel):
    table_id: str
    page_no: int = 1
    caption: Optional[str] = None
    bbox: Optional[BBox] = None
    headers: List[str] = Field(default_factory=list)
    row_labels: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    cells: List[TableCell] = Field(default_factory=list)
    markdown: str = ""


class DocumentSection(BaseModel):
    heading: str
    text: str
    priority: int = 0


class CanonicalDocument(BaseModel):
    parse_time_sec: float
    num_pages: int = 1
    num_tables: int = 0
    tables: List[CanonicalTable] = Field(default_factory=list)
    sections: List[DocumentSection] = Field(default_factory=list)
    narrative_text: str = ""


# --- 2. Evidence & Deterministic Numeric Verification Schemas ---


class EvidencePointer(BaseModel):
    table_id: Optional[str] = Field(None, description="Table identifier, e.g. 'Table 1'")
    page_no: Optional[int] = Field(None, description="1-indexed page number containing the table")
    row_label: Optional[str] = Field(None, description="Row label / model or dataset name in the table")
    col_label: Optional[str] = Field(None, description="Column header / metric name in the table")
    cell_value: Optional[str] = Field(None, description="Exact cell text from the parsed table")
    matched_row_idx: Optional[int] = Field(None, description="Programmatically verified 0-based row index")
    matched_col_idx: Optional[int] = Field(None, description="Programmatically verified 0-based column index")
    verified_in_document: bool = Field(False, description="True only if cell was programmatically verified in parsed table")
    ambiguous_match: bool = Field(False, description="True if multiple distinct cells tied on value and label alignment")
    candidate_match_count: int = Field(0, description="Number of matching cells found for this pointer")
    validation_note: Optional[str] = None


class NumericCheckResult(BaseModel):
    performed: bool = False
    comparison_type: NumericComparisonType = "none"
    comparison_operator: NumericOperator = "eq"
    claimed_value: Optional[float] = None
    evidence_value: Optional[float] = None
    baseline_value: Optional[float] = None
    computed_delta_pp: Optional[float] = None
    computed_relative_pct: Optional[float] = None
    difference: Optional[float] = None
    tolerance: Optional[float] = None
    within_tolerance: Optional[bool] = None
    note: Optional[str] = None


# --- 3. Final Audit Output Schemas ---


class ClaimAudit(BaseModel):
    claim_id: str
    claim_text: str
    section: str
    verdict: Verdict
    llm_verdict: Optional[Verdict] = None
    confidence: Optional[float] = Field(None, ge=0.0, le=1.0)
    explanation: str
    evidence: Optional[EvidencePointer] = None
    evidence_refs: List[EvidencePointer] = Field(default_factory=list)
    numeric_check: Optional[NumericCheckResult] = None
    validation_status: ValidationStatus = "NO_EVIDENCE_CLAIMED"
    retrieved_table_ids: List[str] = Field(default_factory=list)


class AuditReport(BaseModel):
    model_used: str
    audit_mode: AuditMode = "quick"
    parse_time_sec: float
    audit_time_sec: float
    num_pages: int
    num_tables: int
    input_tokens: int = 0
    output_tokens: int = 0
    summary: Dict[str, int]
    validation_summary: Dict[str, int]
    tables: List[CanonicalTable]
    sections: List[DocumentSection] = Field(default_factory=list)
    claims: List[ClaimAudit]
    filename: Optional[str] = None
    file_url: Optional[str] = None
    is_pdf: bool = True
    file_format: str = "pdf"


# --- 4. Structured LLM Schemas (Kept Flat/Simple for Gemini OpenAI-Compat) ---


class ExtractedClaimItem(BaseModel):
    claim_id: str = Field(..., description="Short ID such as C1, C2, ...")
    claim_text: str = Field(..., description="Exact or faithful quantitative/comparative scientific claim from the paper")
    section: str = Field(..., description="Section name, e.g., Abstract, Results, Discussion, Conclusion")
    candidate_table_ids: List[str] = Field(
        default_factory=list,
        description="Table IDs (e.g. ['Table 1']) likely relevant to this claim, or empty list if none",
    )


class ClaimExtractionOutput(BaseModel):
    claims: List[ExtractedClaimItem]


class LLMEvidenceRef(BaseModel):
    table_id: str = Field(..., description="Exact table_id from EXTRACTED TABLES, e.g. 'Table 1'")
    page_no: int = Field(..., description="Page number of the table")
    row_label: str = Field(..., description="Row label in the table")
    col_label: str = Field(..., description="Column header in the table")
    cell_value: str = Field(..., description="Exact cell text copied verbatim from the table")


class LLMNumericSpec(BaseModel):
    comparison_type: NumericComparisonType = Field(
        "none",
        description="'absolute' for a single number match, 'percentage_points' for additive difference (pp), 'relative_percent' for relative % change, or 'none'",
    )
    comparison_operator: NumericOperator = Field(
        "eq",
        description="'eq' for exact/rounded match, 'gt' for 'over/more than/>', 'lt' for 'under/less than/<', 'ge' for 'at least/>=', 'le' for 'at most/<=', 'approx' for 'about/approximately/~'",
    )
    claimed_value: Optional[float] = Field(None, description="Primary numeric value stated in the claim (without % sign)")
    target_cell_value: Optional[str] = Field(None, description="Exact cell text for the target value")
    baseline_cell_value: Optional[str] = Field(None, description="Exact cell text for the baseline value (if comparing two cells)")


class LLMClaimVerificationItem(BaseModel):
    claim_id: str
    verdict: Verdict
    confidence: float = Field(..., ge=0.0, le=1.0)
    explanation: str = Field(..., description="Concise evidence-grounded explanation citing exact table values")
    evidence_refs: List[LLMEvidenceRef] = Field(
        default_factory=list,
        description="1-2 exact table cell references supporting or contradicting the claim; empty if INSUFFICIENT_EVIDENCE",
    )
    numeric_spec: Optional[LLMNumericSpec] = None


class LLMVerificationOutput(BaseModel):
    verifications: List[LLMClaimVerificationItem]
