"""Resolve free-text store hints to accounts table rows."""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Account


def resolve_account(db: Session, hint: str | None) -> Account | None:
    if not hint or not hint.strip():
        return None

    q = hint.strip().lower()
    accounts = list(db.scalars(select(Account)).all())
    if not accounts:
        return None

    # Exact store code
    for acct in accounts:
        if acct.store_code.lower() == q:
            return acct

    # Substring match on name / banner / city / code
    for acct in accounts:
        hay = f"{acct.store_code} {acct.name} {acct.banner} {acct.city}".lower()
        if q in hay or acct.store_code.lower() in q or acct.name.lower() in q:
            return acct

    # Token overlap
    tokens = [t for t in q.replace("#", " ").replace("-", " ").split() if len(t) > 2]
    best: Account | None = None
    best_score = 0
    for acct in accounts:
        hay = f"{acct.store_code} {acct.name} {acct.banner} {acct.city}".lower()
        score = sum(1 for t in tokens if t in hay)
        if score > best_score:
            best_score = score
            best = acct

    return best if best_score > 0 else None


def list_accounts(db: Session) -> list[Account]:
    return list(db.scalars(select(Account).order_by(Account.store_code)).all())


def fuzzy_account_options(db: Session, hint: str | None) -> list[Account]:
    """Return candidates when resolution is ambiguous."""
    if not hint:
        return list_accounts(db)
    resolved = resolve_account(db, hint)
    if resolved:
        return [resolved]
    # Fallback: filter by any overlapping token
    tokens = [t for t in (hint or "").lower().split() if len(t) > 2]
    rows = list_accounts(db)
    if not tokens:
        return rows
    return [
        a
        for a in rows
        if any(t in f"{a.store_code} {a.name} {a.banner}".lower() for t in tokens)
    ] or rows