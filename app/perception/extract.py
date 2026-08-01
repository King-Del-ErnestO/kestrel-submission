"""VLM-backed frame observation. We buy the pixels→JSON read; we own the schema contract."""

from __future__ import annotations

import base64
import json
import mimetypes
from pathlib import Path

from openai import OpenAI

from app.config import settings
from app.schema import FrameObservation, ObservedSku, PricingRead, Zone


SYSTEM = """You are Kestrel's shelf perception tool for a snack & beverage field audit.
You ONLY report what is visibly supported by the image. If a label is unreadable, say so.
Never invent SKUs, prices, or planogram slots you cannot see.
Prefer honest low confidence over a sharp wrong answer.

Return STRICT JSON matching this shape:
{
  "zone": "aisle|endcap|cooler|back_stock|unknown",
  "quality_issues": ["glare"|"blur"|"occlusion"|"angle"|"motion"|"thumb"|"cutoff"|"low_light"|"other"],
  "overall_readability": 0.0-1.0,
  "skus": [
    {
      "brand": "string",
      "product": "string",
      "size_or_pack": "string or null",
      "facings": number or null,
      "shelf_position": "eye_level|top|bottom|unknown",
      "confidence": 0.0-1.0
    }
  ],
  "empty_facings": number,
  "prices": [{"sku_hint": "string or null", "price_text": "string", "confidence": 0.0-1.0}],
  "competitor_notes": ["string"],
  "compliance_notes": ["string"],
  "free_notes": "string"
}
"""


def _has_live_api_key() -> bool:
    key = (settings.openai_api_key or "").strip()
    if not key:
        return False
    # Treat .env.example placeholders as offline mode
    if key in {"sk-...", "sk-xxx", "changeme"} or key.endswith("..."):
        return False
    return True


def observe_frame(frame_path: str, zone_hint: Zone | str = "unknown") -> FrameObservation:
    path = Path(frame_path)
    if not _has_live_api_key():
        return _offline_stub(path, zone_hint)

    client = OpenAI(api_key=settings.openai_api_key)
    data_url = _to_data_url(path)
    user_text = (
        f"Zone hint from the rep: {zone_hint}. "
        "Extract shelf contents for a merchandising audit. "
        "Flag quality issues that would justify a reshoot."
    )

    resp = client.chat.completions.create(
        model=settings.kestrel_vision_model,
        temperature=0.1,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}},
                ],
            },
        ],
    )
    raw = resp.choices[0].message.content or "{}"
    return _parse_observation(raw, str(path), zone_hint)


def _to_data_url(path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(path))
    mime = mime or "image/jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _parse_observation(raw: str, frame_path: str, zone_hint: str) -> FrameObservation:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return FrameObservation(
            zone=_as_zone(zone_hint),
            frame_path=frame_path,
            quality_issues=["parse_error"],
            overall_readability=0.0,
            free_notes="Model returned non-JSON; treat as failed read.",
        )

    zone = _as_zone(data.get("zone") or zone_hint)
    skus: list[ObservedSku] = []
    for item in data.get("skus") or []:
        if not isinstance(item, dict):
            continue
        brand = str(item.get("brand") or "").strip()
        product = str(item.get("product") or "").strip()
        if not brand and not product:
            continue
        skus.append(
            ObservedSku(
                brand=brand or "unknown",
                product=product or "unknown",
                size_or_pack=item.get("size_or_pack"),
                zone=zone,
                facings=item.get("facings"),
                shelf_position=item.get("shelf_position") or "unknown",
                confidence=float(item.get("confidence") or 0.4),
            )
        )

    prices: list[PricingRead] = []
    for item in data.get("prices") or []:
        if not isinstance(item, dict) or not item.get("price_text"):
            continue
        prices.append(
            PricingRead(
                sku_hint=item.get("sku_hint"),
                price_text=str(item["price_text"]),
                zone=zone,
                confidence=float(item.get("confidence") or 0.4),
            )
        )

    return FrameObservation(
        zone=zone,
        frame_path=frame_path,
        quality_issues=[str(x) for x in (data.get("quality_issues") or [])],
        overall_readability=float(data.get("overall_readability") or 0.5),
        skus=skus,
        empty_facings=int(data.get("empty_facings") or 0),
        prices=prices,
        competitor_notes=[str(x) for x in (data.get("competitor_notes") or [])],
        compliance_notes=[str(x) for x in (data.get("compliance_notes") or [])],
        free_notes=str(data.get("free_notes") or ""),
    )


def _as_zone(value: str) -> Zone:
    allowed = {"aisle", "endcap", "cooler", "back_stock", "unknown"}
    v = (value or "unknown").strip().lower().replace(" ", "_")
    if v in {"backstock", "back-stock"}:
        v = "back_stock"
    return v if v in allowed else "unknown"  # type: ignore[return-value]


def _offline_stub(path: Path, zone_hint: str) -> FrameObservation:
    """Deterministic stub so the agent loop is demoable without an API key."""
    zone = _as_zone(zone_hint)
    # Frame files are named {zone}_frame_NNN.jpg; parent dir is the source media stem.
    # Reshoot demos reuse a clearer source (e.g. aisle.jpg) → parent != zone → stronger read.
    source_stem = path.parent.name.lower()
    cooler_is_weak = zone == "cooler" and "cooler" in source_stem
    if cooler_is_weak:
        return FrameObservation(
            zone=zone,
            frame_path=str(path),
            quality_issues=["glare", "blur"],
            overall_readability=0.28,
            skus=[
                ObservedSku(
                    brand="PeakBite",
                    product="Cola",
                    size_or_pack=None,
                    zone=zone,
                    facings=None,
                    shelf_position="unknown",
                    confidence=0.35,
                )
            ],
            empty_facings=0,
            prices=[],
            competitor_notes=[],
            compliance_notes=["Unable to verify planogram due to glare on glass"],
            free_notes="OFFLINE STUB: cooler glare — labels mostly unreadable.",
        )

    # First endcap pass is weak; a reshoot using a different/clearer file succeeds
    endcap_weak = zone == "endcap" and "endcap" in source_stem
    readability = 0.48 if endcap_weak else 0.78
    quality = ["angle"] if endcap_weak else []

    return FrameObservation(
        zone=zone,
        frame_path=str(path),
        quality_issues=quality,
        overall_readability=readability,
        skus=[
            ObservedSku(
                brand="PeakBite",
                product="Original Tortilla Chips",
                size_or_pack="8 oz",
                zone=zone,
                facings=3,
                shelf_position="eye_level",
                confidence=0.8,
            ),
            ObservedSku(
                brand="CrunchMax",
                product="Classic Potato Chips",
                size_or_pack="8 oz",
                zone=zone,
                facings=2,
                shelf_position="eye_level",
                confidence=0.7,
            ),
            ObservedSku(
                brand="PeakBite",
                product="Spicy Tortilla Chips",
                size_or_pack="8 oz",
                zone=zone,
                facings=None if endcap_weak else 1,
                shelf_position="bottom" if zone == "aisle" else "unknown",
                confidence=0.4 if endcap_weak else 0.7,
            ),
        ],
        empty_facings=1 if zone == "aisle" else 0,
        prices=[
            PricingRead(
                sku_hint="PeakBite Original Tortilla Chips",
                price_text="$3.49",
                zone=zone,
                confidence=0.65,
            )
        ],
        competitor_notes=["CrunchMax endcap promo signage visible"] if zone == "endcap" else [],
        compliance_notes=[],
        free_notes=f"OFFLINE STUB observation for zone={zone} from {path.name}",
    )