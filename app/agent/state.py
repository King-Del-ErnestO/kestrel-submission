from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.schema import AgentPhase, FrameObservation, ShelfAuditRecord, Zone, empty_audit


class AgentState(BaseModel):
    phase: AgentPhase = AgentPhase.PLAN
    step: int = 0
    planned_zones: list[Zone] = Field(default_factory=lambda: ["aisle", "endcap", "cooler", "back_stock"])
    pending_zones: list[Zone] = Field(default_factory=list)
    current_zone: Zone | None = None
    observations: list[FrameObservation] = Field(default_factory=list)
    audit: ShelfAuditRecord = Field(default_factory=empty_audit)
    guidance: list[str] = Field(default_factory=list)
    last_decision_reason: str = ""
    awaiting_reshoot_zone: Zone | None = None
    store_hint: str | None = None

    def to_persistable(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @classmethod
    def from_persistable(cls, data: dict[str, Any] | None) -> AgentState:
        if not data:
            return cls()
        return cls.model_validate(data)