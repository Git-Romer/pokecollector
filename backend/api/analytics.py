from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, joinedload
from api.auth import get_current_user
from api.collection import _annotate_scan_photos
from database import get_db
from services.card_values import effective_market_price, normalize_price_field
from services.card_visibility import visible_any_card_filter, visible_set_filter
from services.card_image_overrides import decorate_cards_with_overrides
from services.analytics import aggregate_species_duplicates, sort_top_movers
from services.rarities import canonical_rarity
from services.portfolio_valuation import (
    calculate_portfolio_valuation,
    portfolio_snapshot_fields,
    portfolio_snapshot_payload,
)
from models import CollectionItem, Card, PriceHistory, PortfolioSnapshot, Set, ProductLedgerEntry, Trade, TradeItem, User
import datetime

router = APIRouter()


def _is_cash_trade_item(item: TradeItem) -> bool:
    """Cash rows are marker rows, not just any deleted card with card_id NULL."""
    if item.card_id is not None:
        return False
    if (item.card_name or "").lower() != "cash":
        return False
    if (item.set_id or "").lower() == "cash" and (item.card_number or "").lower() == "cash":
        return True
    return (item.notes or "").lower() in {"cash added to trade", "cash received in trade"}


def _get_item_price(item, price_field="price_trend"):
    """Return the selected market price for a collection item, respecting holo variant."""
    return effective_market_price(item.card, item.variant, price_field)


@router.get("/duplicates")
def get_duplicates(
    price_field: str = Query(default="price_trend", description="Price field to use for value calculation"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get all cards owned more than once, sorted by total value."""
    items = db.query(CollectionItem).join(Card, Card.id == CollectionItem.card_id).options(
        joinedload(CollectionItem.card).joinedload(Card.set_ref)
    ).filter(
        CollectionItem.user_id == current_user.id,
        CollectionItem.quantity > 1,
        visible_any_card_filter(db, current_user.id, "all"),
    ).all()

    price_field = normalize_price_field(price_field)
    # Each row is exactly one owned CollectionItem (not an aggregate), so the
    # owner's own photo can win over the catalogue scan here the same as on
    # the collection page — needs the same has_scan_photo + nested card shape.
    _annotate_scan_photos(db, current_user, items)
    decorate_cards_with_overrides(db, current_user.id, [item.card for item in items])

    result = []
    for item in items:
        if item.card:
            price = _get_item_price(item, price_field)
            result.append({
                "id": item.id,
                "card_id": item.card_id,
                "name": item.card.name,
                "set_name": item.card.set_ref.name if item.card.set_ref else None,
                "images_small": item.card.images_small,
                "custom_image_url": getattr(item.card, "custom_image_url", None),
                "custom_image_url_override": getattr(item.card, "custom_image_url_override", None),
                "custom_image_proxy_url": getattr(item.card, "custom_image_proxy_url", None),
                "quantity": item.quantity,
                "price_market": round(price, 2),
                "total_value": round(price * item.quantity, 2),
                "rarity": item.card.rarity,
                "has_scan_photo": item.has_scan_photo,
                "card": {
                    "id": item.card.id,
                    "name": item.card.name,
                    "images_small": item.card.images_small,
                    "images_large": item.card.images_large,
                    "custom_image_url": getattr(item.card, "custom_image_url", None),
                    "custom_image_url_override": getattr(item.card, "custom_image_url_override", None),
                    "custom_image_proxy_url": getattr(item.card, "custom_image_proxy_url", None),
                },
                "is_custom": bool(item.card.is_custom),
            })

    result.sort(key=lambda x: x["total_value"], reverse=True)
    return result


@router.get("/species-duplicates")
def get_species_duplicates(
    price_field: str = Query(default="price_trend", description="Price field to use for value calculation"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get species owned in more than one printing, valued per printing."""
    return aggregate_species_duplicates(db, current_user.id, price_field=price_field)


@router.get("/top-movers")
def get_top_movers(
    days: int = Query(7, ge=1, le=30),
    price_field: str = Query(default="price_trend", description="Price field to use for value calculation"),
    sort_by: str = Query(
        default="percentage",
        pattern="^(percentage|absolute)$",
        description="Sort top movers by percentage change or absolute value change",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get cards with most price change in last N days."""
    cutoff_date = datetime.date.today() - datetime.timedelta(days=days)
    price_field = normalize_price_field(price_field)
    history_field = price_field if price_field in {"price_market", "price_trend", "price_low"} else "price_market"

    collection_items = db.query(CollectionItem).join(Card, Card.id == CollectionItem.card_id).options(
        joinedload(CollectionItem.card)
    ).filter(
        CollectionItem.user_id == current_user.id,
        visible_any_card_filter(db, current_user.id, "all"),
    ).all()
    if not collection_items:
        return []

    _annotate_scan_photos(db, current_user, collection_items)
    decorate_cards_with_overrides(db, current_user.id, [item.card for item in collection_items])
    # Price movement is per printing, not per condition/variant row. Keep one
    # owner-scoped collection reference so the frontend can fetch its photo.
    collection_item_by_card = {}
    for item in collection_items:
        collection_item_by_card.setdefault(item.card_id, item)

    results = []
    for card_id, collection_item in collection_item_by_card.items():
        card = collection_item.card
        if not card:
            continue

        # Get oldest matching historical price in period. avg1/avg7/avg30 are not
        # stored historically yet, so fall back to market history for those fields.
        history_column = getattr(PriceHistory, history_field)
        old_price_entry = db.query(PriceHistory).filter(
            PriceHistory.card_id == card_id,
            PriceHistory.date >= cutoff_date,
            history_column.isnot(None),
        ).order_by(PriceHistory.date.asc()).first()

        if not old_price_entry:
            continue

        old_price = getattr(old_price_entry, history_field)
        current_price = effective_market_price(card, price_field=history_field)

        change_abs = current_price - old_price
        change_pct = ((current_price - old_price) / old_price * 100) if old_price > 0 else 0

        results.append({
            "collection_item_id": collection_item.id,
            "card_id": card_id,
            "name": card.name,
            "images_small": card.images_small,
            "custom_image_url": getattr(card, "custom_image_url", None),
            "custom_image_url_override": getattr(card, "custom_image_url_override", None),
            "custom_image_proxy_url": getattr(card, "custom_image_proxy_url", None),
            "rarity": card.rarity,
            "is_custom": bool(card.is_custom),
            "has_scan_photo": bool(collection_item.has_scan_photo),
            "current_price": round(current_price, 2),
            "old_price": round(old_price, 2),
            "change_abs": round(change_abs, 2),
            "change_pct": round(change_pct, 1),
        })

    return sort_top_movers(results, sort_by)[:20]


@router.get("/rarity-stats")
def get_rarity_stats(
    price_field: str = Query(default="price_trend", description="Price field to use for value calculation"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get rarity distribution of collection."""
    items = db.query(CollectionItem).join(Card, Card.id == CollectionItem.card_id).options(
        joinedload(CollectionItem.card)
    ).filter(
        CollectionItem.user_id == current_user.id,
        visible_any_card_filter(db, current_user.id, "all"),
    ).all()

    price_field = normalize_price_field(price_field)
    rarity_counts = {}
    rarity_values = {}

    for item in items:
        if item.card:
            rarity = canonical_rarity(item.card.rarity) or "Unknown"
            rarity_counts[rarity] = rarity_counts.get(rarity, 0) + item.quantity
            rarity_values[rarity] = rarity_values.get(rarity, 0) + (
                _get_item_price(item, price_field) * item.quantity
            )

    total = sum(rarity_counts.values())
    result = []
    for rarity, count in rarity_counts.items():
        result.append({
            "rarity": rarity,
            "count": count,
            "percentage": round(count / total * 100, 1) if total > 0 else 0,
            "total_value": round(rarity_values.get(rarity, 0), 2),
        })

    result.sort(key=lambda x: x["count"], reverse=True)
    return result


@router.get("/trades-summary")
def get_trades_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Summarize logged trades for the Analytics investment view."""
    trades = db.query(Trade).filter(Trade.user_id == current_user.id).all()
    items = db.query(TradeItem).filter(TradeItem.user_id == current_user.id).all()

    summary = {
        "trade_count": len(trades),
        "item_count": len(items),
        "outgoing_value": 0.0,
        "incoming_value": 0.0,
        "value_delta": 0.0,
        "outgoing_card_value": 0.0,
        "incoming_card_value": 0.0,
        "card_value_delta": 0.0,
        "outgoing_cash": 0.0,
        "incoming_cash": 0.0,
        "cash_delta": 0.0,
        "outgoing_card_quantity": 0,
        "incoming_card_quantity": 0,
        "product_locked_value": 0.0,
        "product_locked_quantity": 0,
    }

    for trade in trades:
        summary["outgoing_value"] += trade.outgoing_value or 0
        summary["incoming_value"] += trade.incoming_value or 0

    for item in items:
        value = item.value_total or 0
        quantity = int(item.quantity or 0)
        is_cash = _is_cash_trade_item(item)

        if item.direction == "outgoing":
            if is_cash:
                summary["outgoing_cash"] += value
            else:
                summary["outgoing_card_value"] += value
                summary["outgoing_card_quantity"] += quantity
        elif item.direction == "incoming":
            if is_cash:
                summary["incoming_cash"] += value
            else:
                summary["incoming_card_value"] += value
                summary["incoming_card_quantity"] += quantity

    locked_rows = db.query(ProductLedgerEntry).filter(
        ProductLedgerEntry.user_id == current_user.id,
        ProductLedgerEntry.entry_type == "trade_out",
    ).all()
    summary["product_locked_value"] = sum(row.amount or 0 for row in locked_rows)
    summary["product_locked_quantity"] = sum(int(row.quantity or 0) for row in locked_rows)

    summary["value_delta"] = summary["incoming_value"] - summary["outgoing_value"]
    summary["card_value_delta"] = summary["incoming_card_value"] - summary["outgoing_card_value"]
    summary["cash_delta"] = summary["incoming_cash"] - summary["outgoing_cash"]

    money_fields = [
        "outgoing_value", "incoming_value", "value_delta",
        "outgoing_card_value", "incoming_card_value", "card_value_delta",
        "outgoing_cash", "incoming_cash", "cash_delta", "product_locked_value",
    ]
    for field in money_fields:
        summary[field] = round(summary[field], 2)

    return summary


def _take_portfolio_snapshot(db: Session, user_id: int, price_field: str = "price_trend"):
    """Insert a new portfolio snapshot (called on every price sync)."""
    now = datetime.datetime.utcnow()
    valuation = calculate_portfolio_valuation(db, user_id, price_field)

    snapshot = PortfolioSnapshot(
        date=now,
        user_id=user_id,
        **portfolio_snapshot_fields(valuation),
    )
    db.add(snapshot)
    db.commit()


def _bucket_by_week(snapshots):
    """Keep the last snapshot per ISO week."""
    buckets = {}
    for s in snapshots:
        bucket = s.date.strftime('%Y-W%W')
        buckets[bucket] = s
    return list(buckets.values())


def _downsample(snapshots, period: str):
    """Downsample snapshot list based on period."""
    if not snapshots:
        return snapshots

    if period == '1d':
        # raw — every 30 min, ≤ 48 pts — no downsampling needed
        return snapshots

    if period == '1w':
        # 2 per day — keep last value per 12-hour half-day bucket
        buckets = {}
        for s in snapshots:
            half = 'am' if s.date.hour < 12 else 'pm'
            bucket = s.date.strftime('%Y-%m-%d_') + half
            buckets[bucket] = s
        return list(buckets.values())

    if period in ('1m', '3m'):
        # 1 per day — daily last value
        buckets = {}
        for s in snapshots:
            bucket = s.date.strftime('%Y-%m-%d')
            buckets[bucket] = s
        return list(buckets.values())

    if period in ('6m', '1y'):
        return _bucket_by_week(snapshots)

    # max — 1 per week, or 1 per month if > 2 years of data
    if snapshots[-1].date - snapshots[0].date > datetime.timedelta(days=730):
        # 1 per month
        buckets = {}
        for s in snapshots:
            bucket = s.date.strftime('%Y-%m')
            buckets[bucket] = s
        return list(buckets.values())
    return _bucket_by_week(snapshots)


@router.get("/investment-tracker")
def get_investment_tracker(
    period: str = Query('max'),
    price_field: str = Query(default="price_trend", description="Price field to use for current value calculation"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get portfolio value over time with optional period filtering and downsampling."""
    # Always insert a fresh snapshot so the current state is represented
    price_field = normalize_price_field(price_field)
    _take_portfolio_snapshot(db, current_user.id, price_field)

    period = period.lower()

    # Determine cutoff date based on period
    now = datetime.datetime.utcnow()
    cutoff = None
    if period == '1d':
        cutoff = now - datetime.timedelta(days=1)
    elif period == '1w':
        cutoff = now - datetime.timedelta(weeks=1)
    elif period == '1m':
        cutoff = now - datetime.timedelta(days=30)
    elif period == '3m':
        cutoff = now - datetime.timedelta(days=90)
    elif period == '6m':
        cutoff = now - datetime.timedelta(days=180)
    elif period == '1y':
        cutoff = now - datetime.timedelta(days=365)
    # 'max' → no cutoff

    query = db.query(PortfolioSnapshot).filter(
        PortfolioSnapshot.user_id == current_user.id
    ).order_by(PortfolioSnapshot.date.asc())
    if cutoff:
        query = query.filter(PortfolioSnapshot.date >= cutoff)
    snapshots = query.all()

    snapshots = _downsample(snapshots, period)

    return [portfolio_snapshot_payload(snapshot) for snapshot in snapshots]


@router.get("/new-sets")
def get_new_sets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get newly detected sets."""
    new_sets = db.query(Set).filter(Set.is_new == True, visible_set_filter(db, current_user.id, "all")).all()
    return [
        {
            "id": s.id,
            "name": s.name,
            "series": s.series,
            "release_date": s.release_date,
            "total": s.total,
            "images_symbol": s.images_symbol,
            "images_logo": s.images_logo,
        }
        for s in new_sets
    ]
