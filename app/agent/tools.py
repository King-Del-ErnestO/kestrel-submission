"""Tools the agent can call during ACT. Thin wrappers — control logic lives in the loop."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from app.perception.extract import observe_frame
from app.perception.frames import extract_frames
from app.perception.ground import ground_observations
from app.schema import FrameObservation, ShelfAuditRecord, Zone


def tool_extract_frames(media_path: str, zone: Zone) -> list[str]:
    return extract_frames(media_path, zone=zone)


def tool_observe_frames(frame_paths: list[str], zone: Zone) -> list[FrameObservation]:
    return [observe_frame(fp, zone_hint=zone) for fp in frame_paths]


def tool_ground(
    db: Session,
    record: ShelfAuditRecord,
    observations: list[FrameObservation],
    expected_zones: list[str],
) -> ShelfAuditRecord:
    return ground_observations(db, record, observations, expected_zones=expected_zones)


def tool_reconcile_skus(record: ShelfAuditRecord) -> ShelfAuditRecord:
    """Merge near-duplicate SKU rows across zones (same matched code or brand+product)."""
    merged: dict[str, int] = {}
    keep: list = []
    for sku in record.skus_observed:
        key = sku.matched_sku_code or f"{sku.brand.lower()}|{sku.product.lower()}"
        # Keep per-zone rows but boost confidence when same SKU seen in 2+ zones
        zone_key = f"{key}|{sku.zone}"
        if zone_key in merged:
            idx = merged[zone_key]
            prev = keep[idx]
            prev.confidence = min(1.0, max(prev.confidence, sku.confidence) + 0.05)
            if sku.facings is not None:
                prev.facings = max(prev.facings or 0, sku.facings)
        else:
            merged[zone_key] = len(keep)
            keep.append(sku)

    # Cross-zone confirmation bonus
    by_identity: dict[str, list] = {}
    for sku in keep:
        ident = sku.matched_sku_code or f"{sku.brand.lower()}|{sku.product.lower()}"
        by_identity.setdefault(ident, []).append(sku)
    for group in by_identity.values():
        if len({s.zone for s in group}) >= 2:
            for s in group:
                s.confidence = min(1.0, s.confidence + 0.08)

    record.skus_observed = keep
    return record


def describe_media(path: str) -> str:
    p = Path(path)
    return f"{p.name} ({p.stat().st_size} bytes)" if p.exists() else path