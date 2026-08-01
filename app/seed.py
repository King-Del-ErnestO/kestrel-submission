from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, SkuReference


ACCOUNTS = [
    {
        "store_code": "KWIK-1042",
        "name": "Kwik Mart #1042 — Riverside",
        "banner": "Kwik Mart",
        "city": "Riverside",
        "state": "CA",
    },
    {
        "store_code": "FRESH-881",
        "name": "FreshFare Market #881",
        "banner": "FreshFare",
        "city": "Austin",
        "state": "TX",
    },
    {
        "store_code": "CORNER-12",
        "name": "Corner Pantry 12th St",
        "banner": "Corner Pantry",
        "city": "Denver",
        "state": "CO",
    },
]

# Snack & beverage brand catalog — "ours" = Ogentic demo brand "PeakBite"
SKUS = [
    {
        "sku_code": "PB-CHIP-ORIG-8OZ",
        "brand": "PeakBite",
        "product_name": "Original Tortilla Chips",
        "size": "8 oz",
        "category": "snack",
        "is_ours": True,
    },
    {
        "sku_code": "PB-CHIP-SPICY-8OZ",
        "brand": "PeakBite",
        "product_name": "Spicy Tortilla Chips",
        "size": "8 oz",
        "category": "snack",
        "is_ours": True,
    },
    {
        "sku_code": "PB-SODA-COL-12PK",
        "brand": "PeakBite",
        "product_name": "Cola",
        "size": "12-pack cans",
        "category": "beverage",
        "is_ours": True,
    },
    {
        "sku_code": "PB-SODA-LEM-12PK",
        "brand": "PeakBite",
        "product_name": "Lemon Lime Soda",
        "size": "12-pack cans",
        "category": "beverage",
        "is_ours": True,
    },
    {
        "sku_code": "PB-NUT-MIX-6OZ",
        "brand": "PeakBite",
        "product_name": "Trail Nut Mix",
        "size": "6 oz",
        "category": "snack",
        "is_ours": True,
    },
    {
        "sku_code": "CMP-CHIP-CLASSIC-8OZ",
        "brand": "CrunchMax",
        "product_name": "Classic Potato Chips",
        "size": "8 oz",
        "category": "snack",
        "is_ours": False,
    },
    {
        "sku_code": "CMP-CHIP-BBQ-8OZ",
        "brand": "CrunchMax",
        "product_name": "BBQ Potato Chips",
        "size": "8 oz",
        "category": "snack",
        "is_ours": False,
    },
    {
        "sku_code": "CMP-SODA-COL-12PK",
        "brand": "FizzCo",
        "product_name": "Cola",
        "size": "12-pack cans",
        "category": "beverage",
        "is_ours": False,
    },
]


def seed_reference_data(db: Session) -> None:
    if db.scalar(select(Account).limit(1)) is None:
        for row in ACCOUNTS:
            db.add(Account(**row))

    if db.scalar(select(SkuReference).limit(1)) is None:
        for row in SKUS:
            db.add(SkuReference(**row))

    db.commit()