"""Ground raw frame observations into the shelf-audit schema.

This is the product layer: catalog matching, OOS inference, share-of-shelf,
per-field confidence aggregation — not the VLM caption.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from app.config import settings
from app.models import SkuReference
from app.schema import (
    CompetitorActivity,
    ComplianceFlag,
    FieldConfidence,
    FrameObservation,
    OutOfStock,
    PositionFacing,
    ShareOfShelf,
    ShelfAuditRecord,
    ObservedSku,
)


def ground_observations(
    db: Session,
    record: ShelfAuditRecord,
    observations: list[FrameObservation],
    expected_zones: list[str] | None = None,
) -> ShelfAuditRecord:
    catalog = list(db.query(SkuReference).all())
    ours_codes = {s.sku_code for s in catalog if s.is_ours}

    for obs in observations:
        if obs.zone != "unknown" and obs.zone not in record.zones_covered:
            record.zones_covered.append(obs.zone)

        for sku in obs.skus:
            grounded = _match_sku(sku, catalog)
            _upsert_sku(record, grounded)
            record.position_and_facings.append(
                PositionFacing(
                    sku_hint=f"{grounded.brand} {grounded.product}",
                    zone=grounded.zone,
                    shelf_position=grounded.shelf_position or "unknown",
                    facings=grounded.facings,
                    confidence=grounded.confidence,
                )
            )

        if obs.empty_facings > 0:
            record.out_of_stocks.append(
                OutOfStock(
                    evidence="empty_facing",
                    zone=obs.zone,
                    confidence=min(0.7, obs.overall_readability + 0.15),
                    product=f"{obs.empty_facings} empty facing(s) visible",
                )
            )

        for price in obs.prices:
            record.pricing.append(price)

        for note in obs.competitor_notes:
            record.competitor_activity.append(
                CompetitorActivity(
                    description=note,
                    kind="promo_signage" if "promo" in note.lower() or "sign" in note.lower() else "other",
                    zone=obs.zone,
                    confidence=0.55,
                )
            )

        for note in obs.compliance_notes:
            record.compliance_flags.append(
                ComplianceFlag(flag=note, severity="warn", zone=obs.zone, confidence=0.5)
            )

        if obs.free_notes:
            record.notes = (record.notes + " | " if record.notes else "") + obs.free_notes

    # Expected-ours missing from well-read zones → OOS candidates (conservative)
    observed_codes = {s.matched_sku_code for s in record.skus_observed if s.matched_sku_code}
    readable = any(o.overall_readability >= 0.6 for o in observations)
    if readable and ours_codes:
        for sku in catalog:
            if not sku.is_ours:
                continue
            if sku.sku_code in observed_codes:
                continue
            # Only flag missing if we saw the category zone with decent readability
            record.out_of_stocks.append(
                OutOfStock(
                    sku_code=sku.sku_code,
                    brand=sku.brand,
                    product=sku.product_name,
                    evidence="missing_expected",
                    zone=record.zones_covered[0] if record.zones_covered else "unknown",
                    confidence=0.35,  # intentionally soft — absence is hard to prove from a few frames
                )
            )

    record.share_of_shelf = _share_of_shelf(record.skus_observed, catalog)
    _set_zones_missing(record, expected_zones or ["aisle", "endcap", "cooler", "back_stock"])
    record.confidence = _aggregate_confidence(record, observations)
    return record


def _match_sku(sku: ObservedSku, catalog: list[SkuReference]) -> ObservedSku:
    best: SkuReference | None = None
    best_score = 0.0
    needle = f"{sku.brand} {sku.product} {sku.size_or_pack or ''}".lower()

    for ref in catalog:
        hay = f"{ref.brand} {ref.product_name} {ref.size}".lower()
        score = 0.0
        if sku.brand and sku.brand.lower() in hay:
            score += 0.45
        if sku.product:
            for token in sku.product.lower().split():
                if len(token) > 2 and token in hay:
                    score += 0.15
        if sku.size_or_pack and sku.size_or_pack.lower() in hay:
            score += 0.2
        # token overlap bonus
        overlap = sum(1 for t in needle.split() if len(t) > 2 and t in hay)
        score += min(0.3, overlap * 0.05)
        if score > best_score:
            best_score = score
            best = ref

    if best and best_score >= 0.5:
        sku.matched_sku_code = best.sku_code
        # Cap confidence by match quality — don't overclaim identity
        sku.confidence = min(sku.confidence, 0.45 + best_score * 0.5)
    else:
        sku.matched_sku_code = None
        # Unmatched: keep observation but mark less certain
        sku.confidence = min(sku.confidence, 0.5)

    return sku


def _upsert_sku(record: ShelfAuditRecord, sku: ObservedSku) -> None:
    key = (sku.matched_sku_code or f"{sku.brand}|{sku.product}|{sku.size_or_pack}", sku.zone)
    for existing in record.skus_observed:
        ekey = (
            existing.matched_sku_code or f"{existing.brand}|{existing.product}|{existing.size_or_pack}",
            existing.zone,
        )
        if ekey == key:
            # Reconcile: keep higher confidence; merge facings if both present
            if sku.confidence > existing.confidence:
                existing.confidence = sku.confidence
                existing.brand = sku.brand
                existing.product = sku.product
                existing.size_or_pack = sku.size_or_pack or existing.size_or_pack
                existing.matched_sku_code = sku.matched_sku_code or existing.matched_sku_code
            if sku.facings is not None:
                if existing.facings is None:
                    existing.facings = sku.facings
                else:
                    existing.facings = max(existing.facings, sku.facings)
            return
    record.skus_observed.append(sku)


def _share_of_shelf(skus: list[ObservedSku], catalog: list[SkuReference]) -> ShareOfShelf:
    facings_by_brand: dict[str, float] = defaultdict(float)
    for sku in skus:
        facings_by_brand[sku.brand] += float(sku.facings or 1)

    total = sum(facings_by_brand.values())
    if total <= 0:
        return ShareOfShelf(confidence=0.0)

    by_brand = {b: round(100.0 * v / total, 1) for b, v in facings_by_brand.items()}
    ours_brands = {s.brand for s in catalog if s.is_ours}
    ours_pct = sum(pct for brand, pct in by_brand.items() if brand in ours_brands)
    theirs_pct = round(100.0 - ours_pct, 1)
    # Facing counts from a few frames are rough
    conf = 0.55 if any(s.facings for s in skus) else 0.3
    return ShareOfShelf(ours_pct=round(ours_pct, 1), theirs_pct=theirs_pct, by_brand=by_brand, confidence=conf)


def _set_zones_missing(record: ShelfAuditRecord, expected: list[str]) -> None:
    covered = set(record.zones_covered)
    record.zones_missing = [z for z in expected if z not in covered]  # type: ignore[misc]


def _aggregate_confidence(
    record: ShelfAuditRecord, observations: list[FrameObservation]
) -> dict[str, FieldConfidence]:
    weak = settings.confidence_weak_threshold
    avg_read = (
        sum(o.overall_readability for o in observations) / len(observations) if observations else 0.0
    )
    quality_hits = {q for o in observations for q in o.quality_issues}

    def field(name: str, values: list[float], empty_means: str) -> FieldConfidence:
        if not values:
            return FieldConfidence(value=0.0, status="unknown", rationale=empty_means)
        val = sum(values) / len(values)
        status = "filled" if val >= weak else "partial"
        rationale = f"n={len(values)}, mean={val:.2f}"
        if quality_hits:
            rationale += f"; quality issues: {', '.join(sorted(quality_hits))}"
        return FieldConfidence(value=round(val, 3), status=status, rationale=rationale)

    conf: dict[str, FieldConfidence] = {
        "skus_observed": field(
            "skus_observed",
            [s.confidence for s in record.skus_observed],
            "No SKUs confidently readable",
        ),
        "out_of_stocks": field(
            "out_of_stocks",
            [o.confidence for o in record.out_of_stocks],
            "No OOS evidence — absence unproven",
        ),
        "position_and_facings": field(
            "position_and_facings",
            [p.confidence for p in record.position_and_facings],
            "Position/facings not determined",
        ),
        "share_of_shelf": FieldConfidence(
            value=record.share_of_shelf.confidence,
            status="filled"
            if record.share_of_shelf.confidence >= weak
            else ("partial" if record.share_of_shelf.by_brand else "unknown"),
            rationale="Facing-weighted brand share from observed packs",
        ),
        "competitor_activity": field(
            "competitor_activity",
            [c.confidence for c in record.competitor_activity],
            "No competitor activity noted",
        ),
        "pricing": field(
            "pricing",
            [p.confidence for p in record.pricing],
            "No shelf tags legible",
        ),
        "compliance_flags": field(
            "compliance_flags",
            [c.confidence for c in record.compliance_flags],
            "No compliance signals",
        ),
    }

    # Global dampener when frames are weak overall
    if avg_read < weak:
        for key, fc in conf.items():
            if fc.status != "unknown":
                fc.value = round(min(fc.value, avg_read + 0.1), 3)
                fc.status = "partial"
                fc.rationale += "; dampened by weak overall readability"
    return conf