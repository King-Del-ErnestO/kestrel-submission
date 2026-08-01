"""Shelf-audit record schema — extended from the take-home starting schema.

Pushback / extensions (documented in README):
- `session_id` / `visit_status` — interruption & resume are first-class.
- `zones_covered` / `zones_missing` — multi-zone honesty without inventing coverage.
- `actions_taken` — audit trail of agent decisions (reshoot/ask/flag/move_on).
- `confidence` is an object keyed by field name, not a single float.
- `skus_observed[].matched_sku_code` — grounding to reference catalog.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


Zone = Literal["aisle", "endcap", "cooler", "back_stock", "unknown"]
NextAction = Literal["reshoot", "ask_closer", "reconcile", "move_on", "flag_escalate", "complete"]


class FieldConfidence(BaseModel):
    value: float = Field(ge=0.0, le=1.0)
    status: Literal["filled", "partial", "unknown"] = "unknown"
    rationale: str = ""


class ObservedSku(BaseModel):
    brand: str
    product: str
    size_or_pack: str | None = None
    zone: Zone = "unknown"
    facings: int | None = None
    shelf_position: Literal["eye_level", "top", "bottom", "unknown"] | None = "unknown"
    matched_sku_code: str | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)


class OutOfStock(BaseModel):
    sku_code: str | None = None
    brand: str | None = None
    product: str | None = None
    evidence: Literal["empty_facing", "missing_expected", "unclear"] = "unclear"
    zone: Zone = "unknown"
    confidence: float = Field(ge=0.0, le=1.0, default=0.4)


class PositionFacing(BaseModel):
    sku_hint: str
    zone: Zone
    shelf_position: Literal["eye_level", "top", "bottom", "unknown"] = "unknown"
    facings: int | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)


class ShareOfShelf(BaseModel):
    ours_pct: float | None = None
    theirs_pct: float | None = None
    by_brand: dict[str, float] = Field(default_factory=dict)
    confidence: float = Field(ge=0.0, le=1.0, default=0.3)


class CompetitorActivity(BaseModel):
    description: str
    kind: Literal["new_product", "display", "promo_signage", "price_drop", "other"] = "other"
    zone: Zone = "unknown"
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)


class PricingRead(BaseModel):
    sku_hint: str | None = None
    price_text: str
    zone: Zone = "unknown"
    confidence: float = Field(ge=0.0, le=1.0, default=0.4)


class ComplianceFlag(BaseModel):
    flag: str
    severity: Literal["info", "warn", "critical"] = "warn"
    zone: Zone = "unknown"
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)


class AgentAction(BaseModel):
    step: int
    action: NextAction
    reason: str
    zone: Zone | None = None
    guidance_to_rep: str | None = None


class ShelfAuditRecord(BaseModel):
    store: str | None = None
    account_id: int | None = None
    store_code: str | None = None
    session_id: int | None = None
    visit_status: Literal["in_progress", "completed", "interrupted"] = "in_progress"
    zones_covered: list[Zone] = Field(default_factory=list)
    zones_missing: list[Zone] = Field(default_factory=list)
    skus_observed: list[ObservedSku] = Field(default_factory=list)
    out_of_stocks: list[OutOfStock] = Field(default_factory=list)
    position_and_facings: list[PositionFacing] = Field(default_factory=list)
    share_of_shelf: ShareOfShelf = Field(default_factory=ShareOfShelf)
    competitor_activity: list[CompetitorActivity] = Field(default_factory=list)
    pricing: list[PricingRead] = Field(default_factory=list)
    compliance_flags: list[ComplianceFlag] = Field(default_factory=list)
    confidence: dict[str, FieldConfidence] = Field(default_factory=dict)
    field_summary: str = ""
    notes: str = ""
    actions_taken: list[AgentAction] = Field(default_factory=list)
    source_video_paths: list[str] = Field(default_factory=list)

    def ensure_confidence_defaults(self) -> None:
        fields = [
            "skus_observed",
            "out_of_stocks",
            "position_and_facings",
            "share_of_shelf",
            "competitor_activity",
            "pricing",
            "compliance_flags",
        ]
        for name in fields:
            if name not in self.confidence:
                self.confidence[name] = FieldConfidence(
                    value=0.0, status="unknown", rationale="Not yet observed"
                )


class FrameObservation(BaseModel):
    """Raw structured read from a single frame — before catalog grounding."""

    zone: Zone = "unknown"
    frame_path: str = ""
    quality_issues: list[str] = Field(default_factory=list)
    overall_readability: float = Field(ge=0.0, le=1.0, default=0.5)
    skus: list[ObservedSku] = Field(default_factory=list)
    empty_facings: int = 0
    prices: list[PricingRead] = Field(default_factory=list)
    competitor_notes: list[str] = Field(default_factory=list)
    compliance_notes: list[str] = Field(default_factory=list)
    free_notes: str = ""


class AgentDecision(BaseModel):
    next_action: NextAction
    reason: str
    target_zone: Zone | None = None
    guidance_to_rep: str | None = None
    weak_fields: list[str] = Field(default_factory=list)
    should_persist: bool = False
    visit_complete: bool = False


class AgentPhase(str, Enum):
    PLAN = "plan"
    ACT = "act"
    OBSERVE = "observe"
    REFLECT = "reflect"
    DONE = "done"


def empty_audit() -> ShelfAuditRecord:
    record = ShelfAuditRecord()
    record.ensure_confidence_defaults()
    return record


def audit_to_dict(record: ShelfAuditRecord) -> dict[str, Any]:
    return record.model_dump(mode="json")