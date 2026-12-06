from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from api.auth import get_current_user
from api.cards import _card_to_dict
from database import get_db
from models import Card, CollectionItem, ProductPurchase, User, WishlistItem
from services.card_values import effective_market_price, normalize_price_field
from services.card_visibility import visible_card_filter
from services.digital_sets import digital_sets_enabled
from services.public_profile_feature import public_profiles_enabled
from services.portfolio_valuation import calculate_portfolio_valuation

router = APIRouter()


ACHIEVEMENTS = [
    {
        "id": "first_card",
        "name_key": "achievements.firstCard",
        "description_key": "achievements.firstCardDesc",
        "badge_id": 1,
        "metric": "total_cards",
        "target": 1,
    },
    {
        "id": "collector_10",
        "name_key": "achievements.collector10",
        "description_key": "achievements.collector10Desc",
        "badge_id": 2,
        "metric": "total_cards",
        "target": 10,
    },
    {
        "id": "collector_50",
        "name_key": "achievements.collector50",
        "description_key": "achievements.collector50Desc",
        "badge_id": 3,
        "metric": "total_cards",
        "target": 50,
    },
    {
        "id": "collector_100",
        "name_key": "achievements.collector100",
        "description_key": "achievements.collector100Desc",
        "badge_id": 4,
        "metric": "total_cards",
        "target": 100,
    },
    {
        "id": "collector_500",
        "name_key": "achievements.collector500",
        "description_key": "achievements.collector500Desc",
        "badge_id": 5,
        "metric": "total_cards",
        "target": 500,
    },
    {
        "id": "collector_1000",
        "name_key": "achievements.collector1000",
        "description_key": "achievements.collector1000Desc",
        "badge_id": 6,
        "metric": "total_cards",
        "target": 1000,
    },
    {
        "id": "first_set",
        "name_key": "achievements.firstSet",
        "description_key": "achievements.firstSetDesc",
        "badge_id": 7,
        "metric": "sets_completed",
        "target": 1,
    },
    {
        "id": "set_master_5",
        "name_key": "achievements.setMaster5",
        "description_key": "achievements.setMaster5Desc",
        "badge_id": 8,
        "metric": "sets_completed",
        "target": 5,
    },
    {
        "id": "set_master_10",
        "name_key": "achievements.setMaster10",
        "description_key": "achievements.setMaster10Desc",
        "badge_id": 9,
        "metric": "sets_completed",
        "target": 10,
    },
    {
        "id": "big_spender_100",
        "name_key": "achievements.bigSpender100",
        "description_key": "achievements.bigSpender100Desc",
        "badge_id": 10,
        "metric": "total_value",
        "target": 100,
    },
    {
        "id": "big_spender_500",
        "name_key": "achievements.bigSpender500",
        "description_key": "achievements.bigSpender500Desc",
        "badge_id": 11,
        "metric": "total_value",
        "target": 500,
    },
    {
        "id": "big_spender_1000",
        "name_key": "achievements.bigSpender1000",
        "description_key": "achievements.bigSpender1000Desc",
        "badge_id": 12,
        "metric": "total_value",
        "target": 1000,
    },
    {
        "id": "big_spender_5000",
        "name_key": "achievements.bigSpender5000",
        "description_key": "achievements.bigSpender5000Desc",
        "badge_id": 13,
        "metric": "total_value",
        "target": 5000,
    },
    {
        "id": "investor",
        "name_key": "achievements.investor",
        "description_key": "achievements.investorDesc",
        "badge_id": 14,
        "metric": "positive_pnl_flag",
        "target": 1,
    },
    {
        "id": "diversifier",
        "name_key": "achievements.diversifier",
        "description_key": "achievements.diversifierDesc",
        "badge_id": 15,
        "metric": "set_diversity",
        "target": 10,
    },
    {
        "id": "diversifier_25",
        "name_key": "achievements.diversifier25",
        "description_key": "achievements.diversifier25Desc",
        "badge_id": 16,
        "metric": "set_diversity",
        "target": 25,
    },
    {
        "id": "wishlist_hunter",
        "name_key": "achievements.wishlistHunter",
        "description_key": "achievements.wishlistHunterDesc",
        "badge_id": 17,
        "metric": "wishlist_count",
        "target": 5,
    },
    {
        "id": "first_sale",
        "name_key": "achievements.firstSale",
        "description_key": "achievements.firstSaleDesc",
        "badge_id": 18,
        "metric": "sold_products_count",
        "target": 1,
    },
    {
        "id": "trader",
        "name_key": "achievements.trader",
        "description_key": "achievements.traderDesc",
        "badge_id": 19,
        "metric": "sold_products_count",
        "target": 10,
    },
    {
        "id": "rare_finder",
        "name_key": "achievements.rareFinder",
        "description_key": "achievements.rareFinderDesc",
        "badge_id": 20,
        "metric": "illustration_rare_flag",
        "target": 1,
    },
]


def _card_payload(card: Card | None):
    """Catalogue detail for a card shown on someone else's profile.

    The card modal renders rarity, HP, artist, types and supertype, so a
    summary of just a name and a thumbnail leaves its overview blank. The raw
    custom_image_url stays behind: images resolve through the card-id proxy,
    and it is a user-supplied URL on another user's card.
    """
    if not card:
        return None
    payload = _card_to_dict(card)
    custom_image_url = payload.pop("custom_image_url", None)
    # The viewer is not the owner of this card, so no per-user override fields
    # may travel with a shared or public payload.
    payload.pop("custom_image_url_override", None)
    payload.pop("custom_image_proxy_url", None)
    payload["has_custom_image_fallback"] = bool(
        custom_image_url and not (card.images_small or card.images_large)
    )
    return payload


def _load_user_stats(db: Session, user_ids: list[int] | None = None, price_field: str = "price_trend"):
    price_field = normalize_price_field(price_field)
    sharing_enabled = public_profiles_enabled(db)

    from services.card_values import effective_price_quote, cross_language_tcgplayer_fallback_enabled

    def _get_quote(row):
        return effective_price_quote(row, getattr(row, "variant", None), price_field,
            allow_cross_language=cross_language_tcgplayer_fallback_enabled(db))

    def _get_price(row):
        return _get_quote(row)["amount"]

    user_query = db.query(User).filter(User.is_active == True)
    if user_ids is not None:
        user_query = user_query.filter(User.id.in_(user_ids))
    users = user_query.order_by(User.username.asc()).all()
    if not users:
        return {}

    active_user_ids = [user.id for user in users]

    collection_query = db.query(
        CollectionItem.user_id,
        CollectionItem.card_id,
        CollectionItem.quantity,
        CollectionItem.purchase_price,
        CollectionItem.variant,
        Card.id.label("card_db_id"),
        Card.name,
        Card.images_small,
        Card.images_large,
        Card.data_source_lang,
        Card.price_source_lang,
        Card.image_source_lang,
        Card.custom_image_url,
        Card.price_market,
        Card.price_low,
        Card.price_trend,
        Card.price_avg1,
        Card.price_avg7,
        Card.price_avg30,
        Card.price_market_holo,
        Card.price_low_holo,
        Card.price_trend_holo,
        Card.price_avg1_holo,
        Card.price_avg7_holo,
        Card.price_avg30_holo,
        Card.price_tcg_normal_market,
        Card.price_tcg_holo_market,
        Card.price_tcg_reverse_market,
        Card.price_tcg_first_edition_market,
        Card.price_tcg_usd_to_eur,
        Card.set_id,
        Card.lang,
        Card.rarity,
    ).join(
        Card, CollectionItem.card_id == Card.id
    ).filter(
        CollectionItem.user_id.in_(active_user_ids),
        Card.is_custom == False,
    )
    if not digital_sets_enabled(db):
        collection_query = collection_query.filter(Card.is_digital == False)
    collection_rows = collection_query.all()

    set_sizes = {
        (row.set_id, row.lang): row.card_count
        for row in db.query(
            Card.set_id,
            Card.lang,
            func.count(Card.id).label("card_count"),
        ).filter(
            Card.set_id.isnot(None),
            Card.is_custom == False,
        ).group_by(
            Card.set_id, Card.lang
        ).all()
    }

    wishlist_query = db.query(
        WishlistItem.user_id,
        func.count(WishlistItem.id).label("count"),
    ).join(
        Card, WishlistItem.card_id == Card.id
    ).filter(
        WishlistItem.user_id.in_(active_user_ids),
        Card.is_custom == False,
    )
    if not digital_sets_enabled(db):
        wishlist_query = wishlist_query.filter(Card.is_digital == False)
    wishlist_counts = {
        row.user_id: row.count
        for row in wishlist_query.group_by(
            WishlistItem.user_id
        ).all()
    }

    sold_product_counts = {
        row.user_id: row.count
        for row in db.query(
            ProductPurchase.user_id,
            func.count(ProductPurchase.id).label("count"),
        ).filter(
            ProductPurchase.user_id.in_(active_user_ids),
            ProductPurchase.sold_price.isnot(None),
        ).group_by(
            ProductPurchase.user_id
        ).all()
    }

    items_by_user = defaultdict(list)
    for row in collection_rows:
        items_by_user[row.user_id].append(row)

    stats = {}
    most_valuable_rows: dict[int, object] = {}

    for user in users:
        rows = items_by_user.get(user.id, [])
        total_cards = sum(row.quantity or 0 for row in rows)
        unique_card_ids = {row.card_id for row in rows}
        valuation = calculate_portfolio_valuation(db, user.id, price_field)

        most_valuable = None
        if rows:
            most_valuable_rows[user.id] = max(rows, key=lambda row: _get_price(row))

        owned_by_set = defaultdict(set)
        owned_set_ids = set()
        has_illustration_rare = False
        for row in rows:
            if row.set_id:
                owned_by_set[(row.set_id, row.lang)].add(row.card_id)
                owned_set_ids.add(row.set_id)
            if row.rarity and "illustration rare" in row.rarity.lower():
                has_illustration_rare = True

        sets_completed = 0
        for set_key, owned_cards in owned_by_set.items():
            total_in_set = set_sizes.get(set_key, 0)
            if total_in_set > 0 and len(owned_cards) >= total_in_set:
                sets_completed += 1

        total_value = valuation.total_value
        total_cost = valuation.active_cost_basis
        pnl = valuation.total_pnl
        pnl_pct = (pnl / valuation.performance_cost_basis) * 100 if valuation.performance_cost_basis > 0 else None

        stats[user.id] = {
            "user_id": user.id,
            "username": user.username,
            "avatar_id": user.avatar_id,
            "role": user.role,
            "total_cards": total_cards,
            "unique_cards": len(unique_card_ids),
            "total_value": round(total_value, 2),
            "most_valuable_card": most_valuable,
            "sets_completed": sets_completed,
            "total_invested": round(total_cost, 2),
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 2) if pnl_pct is not None else None,
            "set_diversity": len(owned_set_ids),
            "wishlist_count": wishlist_counts.get(user.id, 0),
            "sold_products_count": sold_product_counts.get(user.id, 0),
            "positive_pnl_flag": 1 if pnl > 0 else 0,
            "illustration_rare_flag": 1 if has_illustration_rare else 0,
            "public_handle": user.public_handle if sharing_enabled and user.is_profile_public else None,
        }

    if most_valuable_rows:
        card_ids = {row.card_db_id for row in most_valuable_rows.values()}
        cards = {
            card.id: card
            for card in db.query(Card)
            .options(joinedload(Card.set_ref))
            .filter(Card.id.in_(card_ids))
            .all()
        }
        for user_id, row in most_valuable_rows.items():
            payload = _card_payload(cards.get(row.card_db_id))
            if payload is None:
                continue
            quote = _get_quote(row)
            # The row carries the variant-aware price and the language the copy
            # was actually valued in, which the card alone cannot know.
            payload.update({
                "id": row.card_db_id,
                "card_id": row.card_db_id,
                "price_market": round(_get_price(row), 2),
                "market_value": round(quote["amount"], 2),
                "price_source": quote["source"],
                "variant": row.variant,
                "data_source_lang": row.data_source_lang,
                "price_source_lang": "en" if quote["source"] == "tcgplayer" else row.price_source_lang,
                "image_source_lang": row.image_source_lang,
            })
            stats[user_id]["most_valuable_card"] = payload

    return stats


@router.get("/leaderboard")
def get_leaderboard(
    price_field: str = Query(default="price_trend", description="Price field to use for value calculation"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stats = _load_user_stats(db, price_field=price_field)
    leaderboard = sorted(
        stats.values(),
        key=lambda entry: (entry["total_value"], entry["total_cards"], entry["unique_cards"]),
        reverse=True,
    )
    return leaderboard


@router.get("/compare/{user_id}")
def compare_users(
    user_id: int,
    price_field: str = Query(default="price_trend", description="Price field to use for value calculation"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot compare user to self")

    other_user = db.query(User).filter(User.id == user_id, User.is_active == True).first()
    if not other_user:
        raise HTTPException(status_code=404, detail="User not found")

    stats = _load_user_stats(db, [current_user.id, user_id], price_field=price_field)
    if current_user.id not in stats or user_id not in stats:
        raise HTTPException(status_code=404, detail="Comparison users not found")

    user_a_cards = {
        row.card_id: row
        for row in db.query(
            CollectionItem.card_id,
            CollectionItem.quantity,
            Card.name,
            Card.images_small,
            Card.images_large,
            Card.data_source_lang,
            Card.price_source_lang,
            Card.image_source_lang,
            Card.custom_image_url,
        ).join(
            Card, CollectionItem.card_id == Card.id
        ).filter(
            CollectionItem.user_id == current_user.id,
            Card.is_custom == False,
            visible_card_filter(db, current_user.id, "all"),
        ).all()
    }
    user_b_cards = {
        row.card_id: row
        for row in db.query(
            CollectionItem.card_id,
            CollectionItem.quantity,
            Card.name,
            Card.images_small,
            Card.images_large,
            Card.data_source_lang,
            Card.price_source_lang,
            Card.image_source_lang,
            Card.custom_image_url,
        ).join(
            Card, CollectionItem.card_id == Card.id
        ).filter(
            CollectionItem.user_id == user_id,
            Card.is_custom == False,
            visible_card_filter(db, user_id, "all"),
        ).all()
    }

    user_a_wishlist = {
        row.card_id
        for row in db.query(WishlistItem.card_id).join(Card, Card.id == WishlistItem.card_id).filter(
            WishlistItem.user_id == current_user.id,
            Card.is_custom == False,
            visible_card_filter(db, current_user.id, "all"),
        ).all()
    }
    user_b_wishlist = set()
    if (
        public_profiles_enabled(db)
        and other_user.is_profile_public
        and (other_user.wishlist_visibility or "private") in {"trade_matches", "public"}
    ):
        user_b_wishlist = {
            row.card_id
            for row in db.query(WishlistItem.card_id).join(Card, Card.id == WishlistItem.card_id).filter(
                WishlistItem.user_id == user_id,
                Card.is_custom == False,
                visible_card_filter(db, user_id, "all"),
            ).all()
        }

    overlap = len(set(user_a_cards) & set(user_b_cards))
    only_a = len(set(user_a_cards) - set(user_b_cards))
    only_b = len(set(user_b_cards) - set(user_a_cards))

    trade_suggestions = []
    seen_pairs = set()

    for owner_stats, wants_stats, owner_cards, wanted_cards in [
        (stats[current_user.id], stats[user_id], user_a_cards, user_b_wishlist),
        (stats[user_id], stats[current_user.id], user_b_cards, user_a_wishlist),
    ]:
        for card_id, row in owner_cards.items():
            if row.quantity <= 1 or card_id not in wanted_cards:
                continue
            pair = (card_id, owner_stats["user_id"], wants_stats["user_id"])
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            trade_suggestions.append({
                "card_id": card_id,
                "card_name": row.name,
                "images_small": row.images_small,
                "data_source_lang": row.data_source_lang,
                "price_source_lang": row.price_source_lang,
                "image_source_lang": row.image_source_lang,
                "has_custom_image_fallback": bool(
                    row.custom_image_url and not (row.images_small or row.images_large)
                ),
                "owner_username": owner_stats["username"],
                "wants_username": wants_stats["username"],
            })
            if len(trade_suggestions) >= 10:
                break
        if len(trade_suggestions) >= 10:
            break

    return {
        "user_a": stats[current_user.id],
        "user_b": stats[user_id],
        "overlap": overlap,
        "only_a": only_a,
        "only_b": only_b,
        "trade_suggestions": trade_suggestions,
    }


@router.get("/achievements/{user_id}")
def get_achievements(
    user_id: int,
    price_field: str = Query(default="price_trend", description="Price field to use for value calculation"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user = db.query(User).filter(User.id == user_id, User.is_active == True).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    stats = _load_user_stats(db, [user_id], price_field=price_field).get(user_id)
    if not stats:
        raise HTTPException(status_code=404, detail="User stats not found")

    achievements = []
    for config in ACHIEVEMENTS:
        progress = stats.get(config["metric"], 0)
        unlocked = progress >= config["target"]
        achievements.append({
            "id": config["id"],
            "name_key": config["name_key"],
            "description_key": config["description_key"],
            "badge_id": config["badge_id"],
            "unlocked": unlocked,
            "progress": min(progress, config["target"]) if config["target"] == 1 else progress,
            "target": config["target"],
        })

    return {
        "user_id": user.id,
        "username": user.username,
        "avatar_id": user.avatar_id,
        "earned": sum(1 for achievement in achievements if achievement["unlocked"]),
        "total": len(achievements),
        "achievements": achievements,
    }
