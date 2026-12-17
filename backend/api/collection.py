from schemas import BulkRemoveRequest, BulkRemoveResponse, ReleaseAssignmentsRequest
from services.collection_removal_conflicts import removal_conflicts, release_confirmed_assignments, owned_items
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload, selectinload
from typing import List, Optional
from api.auth import get_current_user
from database import get_db
from models import (
    Binder, BinderCard, CollectionItem, CollectionCardPhoto, Card,
    PrintingDetailTag, ProductCard, Set, User,
)
from schemas import (
    CollectionItemCreate, CollectionItemUpdate, CollectionItemResponse, CollectionOfflineManifestResponse,
    BulkCollectionAddRequest, BulkCollectionAddResponse,
    PrintingDetailTagCreate, PrintingDetailTagUpdate, PrintingDetailTagResponse,
)
from services import pokemon_api
from services.card_artwork import warm_card_artwork
from services.card_fallbacks import apply_cross_language_fallbacks, build_missing_language_card
from services.card_upsert import update_existing_card
from services.card_image_overrides import decorate_cards_with_overrides
from services.card_numbers import card_number_matches
from services.collection_photos import MAX_UPLOAD_BYTES, InvalidPhoto, normalize_photo
from services.card_visibility import visible_any_card_filter, visible_card_filter
from services.text_search import accent_insensitive_contains, json_array_text_matches, normalize_search_term
from services.binder_allocations import (
    collection_binder_allocation_counts,
    collection_item_allocated_quantity,
    lock_user_card_allocations,
)
from services.digital_sets import digital_sets_enabled
from services.standard_legality import is_standard_legal_card, is_standard_regulation_mark
from services.tcgdex_languages import SUPPORTED_TCGDEX_LANGUAGES, has_lang_suffix, is_supported_tcgdex_language, normalize_tcgdex_language
from services.collection_csv import collection_import_key, is_valid_collection_purchase_price, merge_collection_import_item
from services.collection_variants import CANONICAL_VARIANTS, normalize_collection_variant
from services.printing_details import normalize_printing_details, parse_printing_details_csv
from services.printing_details import printing_detail_normalized_key
from services.printing_detail_tags import (
    get_or_create_printing_detail_tags,
    printing_detail_keys,
)
from services.card_values import effective_market_price, normalize_price_field
from services.idempotency import (
    SCOPE_COLLECTION_ADD,
    begin_idempotent,
    fingerprint_json,
    replay_response,
)
from services.product_sources import annotate_product_sources, product_sources_by_collection_item
import datetime
import csv
import io
import logging
import hashlib
import json
from urllib.parse import quote

router = APIRouter()
logger = logging.getLogger(__name__)

CSV_IMPORT_LEGACY_COLUMNS = ["set_code", "number", "quantity", "condition", "variant", "lang", "purchase_price"]
CSV_IMPORT_COLUMNS = [*CSV_IMPORT_LEGACY_COLUMNS, "printing_details"]
CSV_IMPORT_MAX_BYTES = 256 * 1024
CSV_IMPORT_MAX_ROWS = 1000
ALLOWED_CONDITIONS = {"Mint", "NM", "LP", "MP", "HP"}
ALLOWED_VARIANTS = set(CANONICAL_VARIANTS)


def _normalize_collection_variant(variant: Optional[str]) -> str:
    return normalize_collection_variant(variant)


def _printing_detail_pairs_or_422(values) -> list[tuple[str, str]]:
    try:
        return normalize_printing_details(values)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _resolve_printing_detail_tags(db: Session, current_user: User, values, **identity) -> list[PrintingDetailTag]:
    pairs = _printing_detail_pairs_or_422(values)
    return get_or_create_printing_detail_tags(
        db, current_user.id, [display_name for display_name, _normalized_name in pairs], **identity
    )

_SET_CODE_API_CACHE: Optional[dict[str, dict[str, List[dict]]]] = None

def _get_item_price(item, price_field="price_trend"):
    """Return the selected market price for a collection item, respecting holo variant."""
    return effective_market_price(item.card, item.variant, price_field)


def _collection_standard_legal_fingerprints(db: Session) -> set[str]:
    rows = db.query(Card.playable_fingerprint, Card.regulation_mark).filter(
        Card.is_custom.is_(False),
        Card.playable_fingerprint.isnot(None),
        Card.regulation_mark.isnot(None),
    ).all()
    return {
        fingerprint
        for fingerprint, regulation_mark in rows
        if fingerprint and is_standard_regulation_mark(regulation_mark)
    }


def _annotate_standard_legality(items: list[CollectionItem], legal_fingerprints: set[str]) -> list[CollectionItem]:
    for item in items:
        item.standard_legal = is_standard_legal_card(item.card, legal_fingerprints)
    return items


def _chunks(values: list, size: int):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _annotate_scan_photos(db: Session, current_user: User, items: list[CollectionItem]) -> list[CollectionItem]:
    """Flag which items have an owner-supplied photo, without loading any bytes.

    Selecting only the foreign key is the point: these rows hold whole JPEGs, and
    a collection query must never drag them along to answer a yes/no question.
    """
    for item in items:
        item.has_scan_photo = False

    card_ids = {item.card_id for item in items if item.card_id}
    if not card_ids:
        return items

    with_photos: set[str] = set()
    for chunk in _chunks(list(card_ids), 500):
        rows = db.query(CollectionCardPhoto.card_id).filter(
            CollectionCardPhoto.user_id == current_user.id,
            CollectionCardPhoto.card_id.in_(chunk),
        ).all()
        with_photos.update(row[0] for row in rows)

    for item in items:
        item.has_scan_photo = item.card_id in with_photos
    return items


def _annotate_collection_items(db: Session, current_user: User, items: list[CollectionItem]) -> list[CollectionItem]:
    item_ids = [item.id for item in items if item.id is not None]
    allocated_by_item = collection_binder_allocation_counts(db, current_user.id, item_ids)
    for item in items:
        allocated = int(allocated_by_item.get(item.id, 0))
        item.allocated_quantity = allocated
        item.available_quantity = max(int(item.quantity or 0) - allocated, 0)
    _annotate_standard_legality(items, _collection_standard_legal_fingerprints(db))
    _annotate_scan_photos(db, current_user, items)
    decorate_cards_with_overrides(db, current_user.id, [item.card for item in items])
    return annotate_product_sources(db, current_user, items)


def _annotate_collection_item(db: Session, current_user: User, item: CollectionItem) -> CollectionItem:
    return _annotate_collection_items(db, current_user, [item])[0]


def _active_product_link_quantity(db: Session, current_user: User, collection_item_id: int) -> int:
    return int(db.query(func.coalesce(func.sum(ProductCard.active_quantity), 0)).filter(
        ProductCard.user_id == current_user.id,
        ProductCard.collection_item_id == collection_item_id,
    ).scalar() or 0)


def _product_link_conflict_detail(
    db: Session,
    current_user: User,
    collection_item_id: int,
    message: str,
) -> dict:
    sources = product_sources_by_collection_item(db, current_user, [collection_item_id])
    return {
        "code": "collection_product_link_conflict",
        "message": message,
        "product_sources": jsonable_encoder(sources.get(collection_item_id, [])),
    }


def _ensure_set_exists_for_card(db: Session, parsed: dict, lang: str, card_data: Optional[dict] = None) -> None:
    set_id = parsed.get("set_id")
    if not set_id:
        return

    existing_set = db.query(Set).filter(
        or_(Set.id == set_id, Set.id == f"{set_id}_{lang}", Set.tcg_set_id == set_id),
        Set.lang == lang,
    ).first()
    if existing_set:
        return

    set_data = card_data.get("set") if card_data else None
    if set_data:
        set_parsed = pokemon_api.parse_set_for_db(set_data)
        if set_parsed.get("is_digital") and not digital_sets_enabled(db):
            raise HTTPException(status_code=404, detail=f"Card {parsed.get('id')} is not available.")
        set_parsed["lang"] = set_data.get("_lang", lang)
        if not has_lang_suffix(set_parsed["id"]):
            set_parsed["id"] = f"{set_id}_{lang}"
        set_parsed["tcg_set_id"] = set_id
        db.add(Set(**set_parsed))
    else:
        db.add(Set(id=f"{set_id}_{lang}", tcg_set_id=set_id, name=set_id, total=0, lang=lang))


def _normalize_request_lang(lang: Optional[str]) -> str:
    normalized = normalize_tcgdex_language(lang or "en")
    if not is_supported_tcgdex_language(normalized):
        raise HTTPException(
            status_code=422,
            detail=f"lang must be one of: {', '.join(SUPPORTED_TCGDEX_LANGUAGES)}",
        )
    return normalized


def _collection_item_language(card_id: str, requested_lang: Optional[str]) -> str:
    """Resolve collection language, treating a composite card id as authoritative."""
    _, detected_lang = pokemon_api.strip_lang_suffix(card_id)
    return _normalize_request_lang(
        detected_lang if has_lang_suffix(card_id) else (requested_lang or "en")
    )


def ensure_card_exists(
    db: Session,
    card_id: str,
    lang: str = "en",
    user_id: int | None = None,
) -> Card:
    """Ensure card exists in DB. If not found locally, try to fetch from TCGdex."""
    tcg_card_id, detected_lang = pokemon_api.strip_lang_suffix(card_id)
    lang = _normalize_request_lang(detected_lang if has_lang_suffix(card_id) else lang)
    card = db.query(Card).filter(Card.id == card_id).first()
    if card and card.is_custom and user_id is not None and card.custom_owner_id != user_id:
        if card.is_shared_template:
            raise HTTPException(
                status_code=409,
                detail="Copy this shared template before adding it.",
            )
        raise HTTPException(status_code=404, detail=f"Card {card_id} is not available.")
    if card and card.is_digital and not digital_sets_enabled(db):
        raise HTTPException(status_code=404, detail=f"Card {card_id} is not available.")
    if not card:
        card_data = pokemon_api.get_card(tcg_card_id, lang=lang)
        if card_data:
            parsed = pokemon_api.parse_card_for_db(card_data, lang=lang)
            parsed = apply_cross_language_fallbacks(db, parsed)
        else:
            parsed = build_missing_language_card(db, tcg_card_id, lang)
            if not parsed:
                raise HTTPException(
                    status_code=404,
                    detail=f"Card {card_id} is not available locally, from TCGdex, or from a sibling-language fallback yet. Please try again after the source data is available or run Sync later."
                )
        _ensure_set_exists_for_card(db, parsed, lang, card_data)
        if parsed.get("set_id"):
            set_row = db.query(Set.is_digital).filter(
                Set.tcg_set_id == parsed["set_id"],
                Set.lang == lang,
            ).first()
            if set_row and set_row[0]:
                parsed["is_digital"] = True
        if parsed.get("is_digital") and not digital_sets_enabled(db):
            raise HTTPException(status_code=404, detail=f"Card {card_id} is not available.")
        card = Card(**parsed)
        db.add(card)
        try:
            db.commit()
            db.refresh(card)
        except Exception:
            db.rollback()
            card = db.query(Card).filter(Card.id == card_id).first()
            if not card:
                raise HTTPException(
                    status_code=404,
                    detail=f"Card {card_id} is not available locally, from TCGdex, or from a sibling-language fallback yet. Please try again after the source data is available or run Sync later."
                )
    return card


def _upsert_collection_item(
    db: Session,
    current_user: User,
    item: CollectionItemCreate,
    *,
    ensure_catalogue_card: bool = True,
) -> tuple[str, CollectionItem]:
    """Stage one collection add and return its action and database row."""
    item_lang = _collection_item_language(item.card_id, item.lang)
    item_variant = _normalize_collection_variant(item.variant)
    requested_tags = _resolve_printing_detail_tags(db, current_user, item.printing_details,
        card_id=item.card_id, lang=item_lang, variant=item_variant)
    requested_tag_keys = printing_detail_keys(requested_tags)

    if item.card_id.startswith("custom-"):
        effective_card_id = item.card_id
        custom_card = db.query(Card).filter(Card.id == item.card_id).first()
        if not custom_card or custom_card.custom_owner_id != current_user.id:
            if custom_card and custom_card.is_shared_template:
                raise HTTPException(status_code=409, detail="Copy this shared template before adding it.")
            raise HTTPException(status_code=404, detail="Custom card not found")
        if custom_card and custom_card.lang:
            item_lang = custom_card.lang
    else:
        tcg_card_id, _ = pokemon_api.strip_lang_suffix(item.card_id)
        effective_card_id = f"{tcg_card_id}_{item_lang}"
        if ensure_catalogue_card:
            ensure_card_exists(db, effective_card_id, lang=item_lang)
        elif db.query(Card.id).filter(Card.id == effective_card_id).first() is None:
            raise HTTPException(status_code=404, detail="Card is no longer available locally.")

    candidates_query = db.query(CollectionItem).filter(
        CollectionItem.card_id == effective_card_id,
        CollectionItem.variant == item_variant,
        CollectionItem.lang == item_lang,
        CollectionItem.condition == item.condition,
        CollectionItem.purchase_price == item.purchase_price,
        CollectionItem.user_id == current_user.id,
    )
    if requested_tag_keys:
        candidates = candidates_query.all()
        existing = next(
            (candidate for candidate in candidates if printing_detail_keys(candidate.printing_detail_tags) == requested_tag_keys),
            None,
        )
    else:
        existing = candidates_query.filter(
            ~CollectionItem.printing_detail_tags.any()
        ).first()

    if existing:
        existing.quantity += item.quantity or 1
        return "updated", existing

    created = CollectionItem(
        card_id=effective_card_id,
        quantity=item.quantity,
        condition=item.condition,
        variant=item_variant,
        purchase_price=item.purchase_price,
        lang=item_lang,
        user_id=current_user.id,
        added_at=datetime.datetime.utcnow(),
    )
    created.printing_detail_tags = requested_tags
    db.add(created)
    return "added", created


def _add_collection_item(db: Session, current_user: User, item: CollectionItemCreate, commit: bool = True) -> str:
    """Add one item and return "added" or "updated"."""
    status, _row = _upsert_collection_item(db, current_user, item)
    if commit:
        db.commit()
    return status


def _schedule_card_artwork_warm(
    background: BackgroundTasks | None,
    db: Session,
    card_ids,
) -> None:
    """Queue best-effort artwork warming for catalogue cards.

    Scheduling must never change the response: a lookup or task-queue failure
    is logged and dropped. Custom cards are skipped here; the warmer also
    refuses them. When no BackgroundTasks instance is supplied (direct calls
    from tests or other code), nothing is scheduled.
    """
    if background is None or not card_ids:
        return
    try:
        candidate_ids = {
            card_id for card_id in card_ids
            if card_id and not str(card_id).startswith("custom-")
        }
        if not candidate_ids:
            return
        catalogue_ids = {
            row[0] for row in db.query(Card.id).filter(
                Card.id.in_(candidate_ids),
                or_(Card.is_custom.is_(None), Card.is_custom.is_(False)),
            ).all()
        }
        for card_id in sorted(catalogue_ids):
            background.add_task(warm_card_artwork, card_id)
    except Exception:
        logger.warning("Could not schedule card artwork warming", exc_info=True)


def _get_api_sets_by_code(include_digital: bool = False) -> dict[str, List[dict]]:
    global _SET_CODE_API_CACHE
    cache_key = "include_digital" if include_digital else "physical_only"
    if _SET_CODE_API_CACHE is not None and cache_key in _SET_CODE_API_CACHE:
        return _SET_CODE_API_CACHE[cache_key]

    index: dict[str, List[dict]] = {}
    for api_set in pokemon_api.get_all_sets(include_digital=include_digital):
        abbr_obj = api_set.get("abbreviation") or {}
        official = abbr_obj.get("official") if isinstance(abbr_obj, dict) else None
        api_id = api_set.get("id")
        for code in {str(v).upper() for v in (official, api_id) if v}:
            index.setdefault(code, []).append(api_set)
    if _SET_CODE_API_CACHE is None:
        _SET_CODE_API_CACHE = {}
    _SET_CODE_API_CACHE[cache_key] = index
    return index


def _cache_set_by_code(db: Session, set_code_upper: str, include_digital: bool) -> None:
    try:
        for api_set in _get_api_sets_by_code(include_digital=include_digital).get(set_code_upper, []):
            parsed_set = pokemon_api.parse_set_for_db(api_set)
            parsed_set["lang"] = api_set.get("_lang", parsed_set.get("lang") or "en")
            existing_set = db.query(Set).filter(Set.id == parsed_set["id"]).first()
            if existing_set:
                for key, value in parsed_set.items():
                    if key != "id" and value is not None:
                        setattr(existing_set, key, value)
            else:
                db.add(Set(**parsed_set))
        db.commit()
    except Exception:
        logger.exception("Failed to cache set metadata for CSV import set_code=%s", set_code_upper)
        db.rollback()


def _matching_sets(db: Session, set_code: str, include_digital: bool | None = None) -> List[Set]:
    if include_digital is None:
        include_digital = digital_sets_enabled(db)
    set_code_upper = set_code.strip().upper()
    set_objs = db.query(Set).filter(
        (func.upper(Set.abbreviation) == set_code_upper) |
        (func.upper(Set.id) == set_code_upper) |
        (func.upper(Set.tcg_set_id) == set_code_upper)
    ).all()
    if not include_digital:
        set_objs = [set_obj for set_obj in set_objs if not set_obj.is_digital]
    if not set_objs:
        _cache_set_by_code(db, set_code_upper, include_digital)
        set_objs = db.query(Set).filter(
            (func.upper(Set.abbreviation) == set_code_upper) |
            (func.upper(Set.id) == set_code_upper) |
            (func.upper(Set.tcg_set_id) == set_code_upper)
        ).all()
        if not include_digital:
            set_objs = [set_obj for set_obj in set_objs if not set_obj.is_digital]
    return set_objs


def _find_card_by_code(db: Session, set_code: str, card_number: str, lang: str) -> Card:
    include_digital = digital_sets_enabled(db)
    set_objs = _matching_sets(db, set_code, include_digital=include_digital)
    if not set_objs:
        raise ValueError(f"set_code '{set_code}' was not found")

    tcg_set_ids = list({s.tcg_set_id or s.id for s in set_objs})
    digital_tcg_set_ids = {s.tcg_set_id or s.id for s in set_objs if s.is_digital}

    def query_card() -> Optional[Card]:
        candidates = db.query(Card).filter(
            Card.set_id.in_(tcg_set_ids),
            Card.lang == lang,
            Card.is_custom.is_(False),
        ).order_by(Card.id.asc()).all()
        return next((card for card in candidates if card_number_matches(card.number, card_number)), None)

    card = query_card()
    if card:
        return card

    for tcg_set_id in tcg_set_ids:
        try:
            set_data = pokemon_api.get_set_cards(tcg_set_id, lang=lang)
            for card_data in set_data.get("cards", []):
                parsed = pokemon_api.parse_card_for_db(card_data, default_set_id=tcg_set_id, lang=lang)
                if tcg_set_id in digital_tcg_set_ids:
                    parsed["is_digital"] = True
                if parsed.get("is_digital") and not include_digital:
                    continue
                parsed = apply_cross_language_fallbacks(db, parsed)
                existing = db.query(Card).filter(Card.id == parsed["id"]).first()
                if existing:
                    update_existing_card(existing, parsed, partial=True)
                else:
                    db.add(Card(**parsed))
            db.commit()
        except Exception:
            logger.exception("Failed to cache cards for CSV import set_id=%s lang=%s", tcg_set_id, lang)
            db.rollback()

    card = query_card()
    if not card:
        raise ValueError(f"card '{set_code} {card_number}' was not found for lang '{lang}'")
    return card


def _parse_import_row(row: dict, row_number: int) -> CollectionItemCreate:
    set_code = (row.get("set_code") or "").strip()
    number = (row.get("number") or "").strip()
    if not set_code or not number:
        raise ValueError("set_code and number are required")

    quantity_raw = (row.get("quantity") or "1").strip() or "1"
    try:
        quantity = int(quantity_raw)
    except ValueError as exc:
        raise ValueError("quantity must be a whole number") from exc
    if quantity < 1 or quantity > 999:
        raise ValueError("quantity must be between 1 and 999")

    condition = (row.get("condition") or "NM").strip() or "NM"
    if condition not in ALLOWED_CONDITIONS:
        raise ValueError(f"condition must be one of: {', '.join(sorted(ALLOWED_CONDITIONS))}")

    variant = _normalize_collection_variant(row.get("variant"))
    if variant not in ALLOWED_VARIANTS:
        raise ValueError(f"variant must be blank or one of: {', '.join(sorted(ALLOWED_VARIANTS))}")

    lang = (row.get("lang") or "en").strip().lower() or "en"
    lang = normalize_tcgdex_language(lang)
    if not is_supported_tcgdex_language(lang):
        raise ValueError(f"lang must be one of: {', '.join(SUPPORTED_TCGDEX_LANGUAGES)}")

    purchase_price_raw = (row.get("purchase_price") or "").strip().replace(",", ".")
    purchase_price = None
    if purchase_price_raw:
        try:
            purchase_price = float(purchase_price_raw)
        except ValueError as exc:
            raise ValueError("purchase_price must be a number") from exc
        if not is_valid_collection_purchase_price(purchase_price):
            raise ValueError("purchase_price must be a finite, non-negative number")

    printing_details = parse_printing_details_csv(row.get("printing_details"))

    return CollectionItemCreate(
        card_id=f"{set_code} {number}",
        quantity=quantity,
        condition=condition,
        variant=variant,
        purchase_price=purchase_price,
        lang=lang,
        printing_details=printing_details,
    )


@router.get("/user/{user_id}", response_model=List[CollectionItemResponse])
def get_user_collection(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """View another user's collection (read-only). Requires authentication."""
    target_user = db.query(User).filter(User.id == user_id, User.is_active == True).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    query = db.query(CollectionItem).join(Card, Card.id == CollectionItem.card_id).options(
        joinedload(CollectionItem.card).joinedload(Card.set_ref)
    ).filter(
        CollectionItem.user_id == user_id,
        Card.is_custom == False,
        # Manual cards remain private outside their owner's explicitly shared
        # binders and template browser.
        visible_card_filter(db, user_id, "all"),
    )
    items = _annotate_standard_legality(query.all(), _collection_standard_legal_fingerprints(db))
    # Personal artwork always belongs to the viewer, not the collection owner.
    decorate_cards_with_overrides(db, current_user.id, [item.card for item in items])
    if user_id == current_user.id:
        return items
    # Sharing another trainer's collection shares its card contents. What the
    # owner paid for a card, and which products it came from, stay private.
    # Build redacted responses instead of mutating the ORM rows: a later flush
    # would otherwise write the redaction back into the owner's data.
    return [
        CollectionItemResponse.model_validate(item).model_copy(
            update={"purchase_price": None, "product_sources": []}
        )
        for item in items
    ]


@router.get("/", response_model=List[CollectionItemResponse])
def get_collection(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    sort_by: Optional[str] = "added_at",
    order: Optional[str] = "desc",
    rule_text: Optional[str] = None,
    printing_detail: Optional[str] = None,
    printing_detail_status: Optional[str] = None,
):
    """Get all collection items, including owner-scoped printing-detail filters."""
    query = db.query(CollectionItem).join(Card, Card.id == CollectionItem.card_id).options(
        joinedload(CollectionItem.card).joinedload(Card.set_ref)
    ).filter(
        CollectionItem.user_id == current_user.id,
        visible_any_card_filter(db, current_user.id, "all"),
    )

    rule_text = normalize_search_term(rule_text)
    if rule_text:
        query = query.filter(or_(
            accent_insensitive_contains(db, Card.card_effect, rule_text),
            json_array_text_matches(db, Card.attacks, ("name", "effect"), rule_text),
            json_array_text_matches(db, Card.abilities, ("name", "effect"), rule_text),
        ))

    sort_col = {
        "added_at": CollectionItem.added_at,
        "quantity": CollectionItem.quantity,
        "purchase_price": CollectionItem.purchase_price,
    }.get(sort_by, CollectionItem.added_at)

    if order == "desc":
        query = query.order_by(sort_col.desc())
    else:
        query = query.order_by(sort_col.asc())

    items = query.all()
    if printing_detail:
        key = _printing_detail_pairs_or_422([printing_detail])[0][1]
        items = [item for item in items if key in printing_detail_keys(item.printing_detail_tags)]
    if printing_detail_status not in (None, "", "custom", "unselected"):
        raise HTTPException(status_code=422, detail="printing_detail_status must be custom or unselected")
    if printing_detail_status == "custom":
        items = [item for item in items if any(not tag.effect_key for tag in item.printing_detail_tags)]
    elif printing_detail_status == "unselected":
        items = [item for item in items if item.mapped_treatment_available
                 and not any(tag.effect_key for tag in item.printing_detail_tags)]
    return _annotate_collection_items(db, current_user, items)


@router.get("/by-species")
def get_collection_by_species(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    price_field: str = "price_trend",
    rule_text: Optional[str] = None,
    language: str = "en",
):
    """Owner-scoped species groups; each collection row appears exactly once."""
    from services.collection_species import collection_species
    items = get_collection(current_user=current_user, db=db, rule_text=rule_text)
    result = collection_species(items, price_field=normalize_price_field(price_field), language=language)
    for group in [*result['groups'], result['other']]:
        group['items'] = [CollectionItemResponse.model_validate(item).model_dump(mode='json') for item in group['items']]
    return result


@router.get("/unfiled-summary")
def get_collection_unfiled_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Copies in collection rows with no allocation to a physical Card List.

    Matches the collection filter's "Not in a physical list" option: a row is
    filed when at least one of its copies is assigned to a binder or Real Deck.
    Planned binders and decks reserve nothing, so they never count as filing.
    """
    filed = (
        db.query(BinderCard.id)
        .join(Binder, Binder.id == BinderCard.binder_id)
        .filter(
            BinderCard.collection_item_id == CollectionItem.id,
            Binder.user_id == current_user.id,
            or_(
                Binder.binder_type.in_(("collection", "physical_deck")),
                Binder.binder_type.is_(None),
            ),
        )
        .exists()
    )
    items, copies = (
        db.query(
            func.count(CollectionItem.id),
            func.coalesce(func.sum(CollectionItem.quantity), 0),
        )
        .join(Card, Card.id == CollectionItem.card_id)
        .filter(
            CollectionItem.user_id == current_user.id,
            visible_any_card_filter(db, current_user.id, "all"),
            ~filed,
        )
        .one()
    )
    return {"items": int(items or 0), "copies": int(copies or 0)}


@router.get("/offline-manifest", response_model=CollectionOfflineManifestResponse)
def get_collection_offline_manifest(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Full owner-scoped snapshot and original artwork URLs for device downloads.

    Private originals use the authenticated image proxy and account-scoped device
    storage, never shared HTTP caches. Missing artwork is explicitly identified.
    This read-only endpoint does not download anything onto the server or device.
    """
    items = get_collection(current_user=current_user, db=db, sort_by="added_at", order="desc", rule_text=None)
    image_urls = set()
    missing = set()
    for item in items:
        card = item.card
        personal_url = getattr(card, 'custom_image_url_override', None)
        personal_proxy = getattr(card, 'custom_image_proxy_url', None)
        if card and not (card.images_small or card.images_large) and personal_url and personal_proxy:
            image_urls.add(personal_proxy)
            continue
        # Include owned private artwork without exposing its upstream URL. The image
        # endpoint still authorizes each download. A thumbnail alone is not an original.
        if card and (card.images_large or (card.custom_image_url and not card.images_small)):
            revision = hashlib.sha256(json.dumps(
                [card.images_large, card.images_small, card.custom_image_url],
                separators=(',', ':'),
            ).encode()).hexdigest()[:16]
            image_urls.add(f"/api/images/card/{quote(card.id, safe='')}/large?v={revision}")
        else:
            image_urls.add("/cardback.jpg")
            missing.add(item.card_id)
    response.headers["Cache-Control"] = "private, no-store"
    return {
        "version": 1,
        "user_id": current_user.id,
        "items": items,
        "image_urls": sorted(image_urls),
        "missing_artwork_card_ids": sorted(missing),
    }


@router.post("/", response_model=CollectionItemResponse)
def add_to_collection(
    item: CollectionItemCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    request: Request = None,
    background: BackgroundTasks = None,
):
    """Add a card to the collection, grouping only identical physical-copy details."""
    idem = begin_idempotent(
        db, current_user, request.headers if request is not None else None,
        scope=SCOPE_COLLECTION_ADD,
        fingerprint=fingerprint_json(SCOPE_COLLECTION_ADD, item.model_dump(mode="json")),
    )
    if idem.replay is not None:
        return replay_response(idem.replay)
    _status, db_item = _upsert_collection_item(db, current_user, item)
    if not idem.active:  # unchanged legacy behaviour
        db.commit()
        db.refresh(db_item)
        _schedule_card_artwork_warm(background, db, [db_item.card_id])
        return _annotate_collection_item(db, current_user, db_item)
    db.flush()
    body = jsonable_encoder(
        CollectionItemResponse.model_validate(_annotate_collection_item(db, current_user, db_item))
    )
    idem.record(db, 200, body)
    db.commit()
    _schedule_card_artwork_warm(background, db, [db_item.card_id])
    return body


@router.post("/bulk-add", response_model=BulkCollectionAddResponse)
def bulk_add_to_collection(
    request: BulkCollectionAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    background: BackgroundTasks = None,
):
    """Add multiple cards to the collection in a single request.

    Each item is committed independently so one invalid card does not roll back
    the whole batch. Existing rows are matched by card, normalized variant,
    language, condition, purchase price, and current user, then quantity is
    incremented. Printing-detail tag sets are part of that exact identity.
    """
    added = 0
    updated = 0
    failed = 0
    errors: List[str] = []
    warmed_card_ids: set[str] = set()

    for item in request.items:
        try:
            status, _row = _upsert_collection_item(db, current_user, item)
            card_id = _row.card_id
            db.commit()
            warmed_card_ids.add(card_id)
            if status == "added":
                added += 1
            else:
                updated += 1
        except HTTPException as exc:
            db.rollback()
            failed += 1
            errors.append(f"{item.card_id}: {exc.detail}")
        except Exception as exc:
            db.rollback()
            failed += 1
            errors.append(f"{item.card_id}: {str(exc)}")

    _schedule_card_artwork_warm(background, db, warmed_card_ids)
    return BulkCollectionAddResponse(added=added, updated=updated, failed=failed, errors=errors)


@router.post("/import-csv", response_model=BulkCollectionAddResponse)
async def import_collection_csv(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    background: BackgroundTasks = None,
):
    """Import collection rows from a strict CSV format.

    Preferred header, in this exact order:
    set_code,number,quantity,condition,variant,lang,purchase_price,printing_details

    The legacy seven-column header remains accepted; it imports with no
    printing-detail tags.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=422, detail="Please upload a .csv file")

    raw = await file.read(CSV_IMPORT_MAX_BYTES + 1)
    if len(raw) > CSV_IMPORT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="CSV file is too large")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="CSV file must be UTF-8 encoded") from exc

    reader = csv.DictReader(io.StringIO(text), delimiter=",")
    if reader.fieldnames not in (CSV_IMPORT_LEGACY_COLUMNS, CSV_IMPORT_COLUMNS):
        raise HTTPException(
            status_code=422,
            detail=f"CSV header must exactly be: {','.join(CSV_IMPORT_COLUMNS)}",
        )

    added = 0
    updated = 0
    failed = 0
    errors: List[str] = []
    row_count = 0
    warmed_card_ids: set[str] = set()
    validated_items: dict[tuple, CollectionItemCreate] = {}

    for row_number, row in enumerate(reader, start=2):
        if None in row:
            failed += 1
            errors.append(f"row {row_number}: too many columns")
            continue
        if not any(str(value or "").strip() for value in row.values()):
            continue
        row_count += 1
        if row_count > CSV_IMPORT_MAX_ROWS:
            raise HTTPException(status_code=413, detail=f"CSV import is limited to {CSV_IMPORT_MAX_ROWS} rows")

        try:
            item = _parse_import_row(row, row_number)
            set_code, card_number = item.card_id.split(" ", 1)
            card = _find_card_by_code(db, set_code, card_number, item.lang or "en")
            validated_item = item.copy(update={"card_id": card.id})
            item_key = collection_import_key(
                validated_item.card_id,
                validated_item.variant,
                validated_item.lang,
                validated_item.condition,
                validated_item.purchase_price,
                validated_item.printing_details,
            )
            merge_collection_import_item(validated_items, item_key, validated_item)
        except ValueError as exc:
            db.rollback()
            failed += 1
            errors.append(f"row {row_number}: {str(exc)}")
        except HTTPException as exc:
            db.rollback()
            failed += 1
            errors.append(f"row {row_number}: {exc.detail}")
        except Exception:
            logger.exception("Unexpected CSV import validation error at row %s", row_number)
            db.rollback()
            failed += 1
            errors.append(f"row {row_number}: unexpected import error")

    if failed:
        return BulkCollectionAddResponse(added=0, updated=0, failed=failed, errors=errors)

    for item in validated_items.values():
        try:
            status = _add_collection_item(db, current_user, item, commit=False)
            warmed_card_ids.add(item.card_id)
            if status == "added":
                added += 1
            else:
                updated += 1
        except HTTPException as exc:
            db.rollback()
            failed += 1
            errors.append(f"{item.card_id}: {exc.detail}")
            return BulkCollectionAddResponse(added=0, updated=0, failed=failed, errors=errors)
        except Exception:
            logger.exception("Unexpected CSV import write error for card_id=%s", item.card_id)
            db.rollback()
            failed += 1
            errors.append(f"{item.card_id}: unexpected import error")
            return BulkCollectionAddResponse(added=0, updated=0, failed=failed, errors=errors)

    db.commit()
    _schedule_card_artwork_warm(background, db, warmed_card_ids)
    return BulkCollectionAddResponse(added=added, updated=updated, failed=failed, errors=errors)


def _printing_detail_tag_response(tag: PrintingDetailTag, usage_count: int = 0) -> PrintingDetailTagResponse:
    return PrintingDetailTagResponse(
        id=tag.id,
        name=tag.name,
        value=tag.value,
        effect_key=tag.effect_key,
        usage_count=int(usage_count or 0),
        created_at=tag.created_at,
    )


def _printing_detail_tag_usage_count(tag: PrintingDetailTag) -> int:
    return sum(
        len(records)
        for records in (
            tag.collection_items,
            tag.product_cards,
            tag.product_ledger_entries,
            tag.trade_items,
        )
    )


@router.get("/printing-detail-options")
def get_printing_detail_options(
    card_id: str,
    lang: str = "en",
    variant: str = "Normal",
    current_user: User = Depends(get_current_user),
):
    from services.printing_treatments import treatment_options
    return treatment_options(card_id, lang, variant, strict=True)


@router.get("/printing-detail-tags", response_model=List[PrintingDetailTagResponse])
def get_printing_detail_tags(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    tags = db.query(PrintingDetailTag).filter(
        PrintingDetailTag.user_id == current_user.id,
    ).options(
        selectinload(PrintingDetailTag.collection_items),
        selectinload(PrintingDetailTag.product_cards),
        selectinload(PrintingDetailTag.product_ledger_entries),
        selectinload(PrintingDetailTag.trade_items),
    ).order_by(func.lower(PrintingDetailTag.name), PrintingDetailTag.id).all()
    return [_printing_detail_tag_response(tag, _printing_detail_tag_usage_count(tag)) for tag in tags]


@router.post("/printing-detail-tags", response_model=PrintingDetailTagResponse)
def create_printing_detail_tag(
    payload: PrintingDetailTagCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    pairs = _printing_detail_pairs_or_422([payload.name])
    display_name, _normalized_name = pairs[0]
    tag = get_or_create_printing_detail_tags(db, current_user.id, [display_name])[0]
    db.commit()
    db.refresh(tag)
    return _printing_detail_tag_response(tag, _printing_detail_tag_usage_count(tag))


@router.put("/printing-detail-tags/{tag_id}", response_model=PrintingDetailTagResponse)
def update_printing_detail_tag(
    tag_id: int,
    payload: PrintingDetailTagUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.query(User.id).filter(User.id == current_user.id).with_for_update().one()
    tag = db.query(PrintingDetailTag).filter(
        PrintingDetailTag.id == tag_id,
        PrintingDetailTag.user_id == current_user.id,
    ).first()
    if not tag:
        raise HTTPException(status_code=404, detail="Printing detail tag not found")
    if tag.effect_key:
        raise HTTPException(status_code=422, detail="Predefined effect-mapped printing details cannot be renamed.")
    display_name, normalized_name = _printing_detail_pairs_or_422([payload.name])[0]
    from services.printing_treatments import treatment_key
    if treatment_key(display_name) is not None:
        raise HTTPException(status_code=422, detail="Custom printing details cannot be converted by renaming.")
    normalized_key = printing_detail_normalized_key(normalized_name)
    collision = db.query(PrintingDetailTag.id).filter(
        PrintingDetailTag.user_id == current_user.id,
        PrintingDetailTag.normalized_key == normalized_key,
        PrintingDetailTag.id != tag.id,
    ).first()
    if collision:
        raise HTTPException(status_code=409, detail="A matching printing detail tag already exists")
    tag.name = display_name
    tag.normalized_name = normalized_name
    tag.normalized_key = normalized_key
    db.commit()
    db.refresh(tag)
    return _printing_detail_tag_response(tag, _printing_detail_tag_usage_count(tag))


@router.delete("/printing-detail-tags/{tag_id}")
def delete_printing_detail_tag(
    tag_id: int,
    confirm: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.query(User.id).filter(User.id == current_user.id).with_for_update().one()
    tag = db.query(PrintingDetailTag).filter(
        PrintingDetailTag.id == tag_id,
        PrintingDetailTag.user_id == current_user.id,
    ).first()
    if not tag:
        raise HTTPException(status_code=404, detail="Printing detail tag not found")
    usage_count = _printing_detail_tag_usage_count(tag)
    if usage_count and not confirm:
        raise HTTPException(
            status_code=409,
            detail=f"This printing detail is used by {usage_count} record(s). Confirm deletion to remove it everywhere.",
        )
    db.delete(tag)
    db.commit()
    return {"message": "Printing detail tag deleted", "detached_from": usage_count}

@router.put("/{item_id}", response_model=CollectionItemResponse)
def update_collection_item(
    item_id: int,
    update: CollectionItemUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update a collection item."""
    item = db.query(CollectionItem).filter(
        CollectionItem.id == item_id,
        CollectionItem.user_id == current_user.id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Collection item not found")

    # Use exclude_unset so only fields explicitly sent in the request are updated.
    # Explicit null variants are rejected; purchase_price may still be cleared with null.
    update_data = update.model_dump(exclude_unset=True)
    if "variant" in update_data:
        if update_data["variant"] is None:
            raise HTTPException(
                status_code=422,
                detail=f"variant must be one of: {', '.join(CANONICAL_VARIANTS)}",
            )
        update_data["variant"] = _normalize_collection_variant(update_data.get("variant"))
    printing_details_marker = object()
    requested_printing_details = update_data.pop("printing_details", printing_details_marker)
    requested_tag_pairs = None
    if requested_printing_details is not printing_details_marker:
        requested_tag_pairs = _printing_detail_pairs_or_422(requested_printing_details)
    initial_card_id = item.card_id

    # Cache a missing language variant before taking the final row lock because
    # ensure_card_exists may commit. The item is then re-locked and revalidated.
    new_lang = update_data.get("lang")
    if new_lang and new_lang != item.lang:
        card = db.query(Card).filter(Card.id == item.card_id).first()
        if card and not card.is_custom:
            tcg_id, _ = pokemon_api.strip_lang_suffix(item.card_id)
            new_card_id = f"{tcg_id}_{new_lang}"
            ensure_card_exists(db, new_card_id, lang=new_lang)
            update_data["card_id"] = new_card_id

    lock_user_card_allocations(db, current_user.id)
    item = db.query(CollectionItem).filter(
        CollectionItem.id == item_id,
        CollectionItem.user_id == current_user.id,
    ).populate_existing().with_for_update(of=CollectionItem).first()
    if not item:
        raise HTTPException(status_code=404, detail="Collection item not found")
    if item.card_id != initial_card_id:
        raise HTTPException(
            status_code=409,
            detail="Collection item changed while updating; please try again",
        )

    active_linked_quantity = _active_product_link_quantity(db, current_user, item.id)
    allocated_quantity = collection_item_allocated_quantity(db, current_user.id, item.id)
    if "quantity" in update_data and update_data["quantity"] is not None:
        if update_data["quantity"] < active_linked_quantity:
            raise HTTPException(
                status_code=409,
                detail=_product_link_conflict_detail(
                    db,
                    current_user,
                    item.id,
                    f"Collection quantity cannot be lower than {active_linked_quantity} active product-linked {'copy' if active_linked_quantity == 1 else 'copies'}. Sell or unlink {'that product card' if active_linked_quantity == 1 else 'those product cards'} first.",
                ),
            )
        if update_data["quantity"] < allocated_quantity:
            raise HTTPException(
                status_code=409,
                detail=f"Collection quantity cannot be lower than {allocated_quantity} {'copy' if allocated_quantity == 1 else 'copies'} allocated to Card Lists. Release {'that copy' if allocated_quantity == 1 else 'those copies'} first.",
            )

    protected_changes = {
        field: update_data[field]
        for field in ("condition", "variant", "lang", "purchase_price")
        if field in update_data and update_data[field] != getattr(item, field)
    }
    if requested_tag_pairs is not None:
        requested_keys = frozenset(normalized for _name, normalized in requested_tag_pairs)
        if requested_keys != printing_detail_keys(item.printing_detail_tags):
            protected_changes["printing_details"] = requested_keys
    if active_linked_quantity > 0 and protected_changes:
        raise HTTPException(
            status_code=409,
            detail=_product_link_conflict_detail(
                db,
                current_user,
                item.id,
                "This exact collection row is linked to a product. Unlink or sell the product-linked copies before changing variant, printing details, condition, language, or purchase price.",
            ),
        )

    old_card_id = item.card_id

    if "card_id" in update_data and update_data["card_id"] != item.card_id:
        deck_allocation = db.query(BinderCard.id).join(
            Binder, Binder.id == BinderCard.binder_id
        ).filter(
            BinderCard.collection_item_id == item.id,
            Binder.user_id == current_user.id,
            Binder.binder_type == "physical_deck",
        ).first()
        if deck_allocation:
            raise HTTPException(
                status_code=409,
                detail="This exact collection row is allocated to a deck. Release it from the deck before changing its card or language.",
            )
        db.query(BinderCard).filter(BinderCard.collection_item_id == item.id).update(
            {BinderCard.card_id: update_data["card_id"]},
            synchronize_session=False,
        )

    from services.printing_treatments import validate_treatments
    try:
        validate_treatments(
            [name for name, _ in requested_tag_pairs] if requested_tag_pairs is not None
            else [tag.value for tag in item.printing_detail_tags],
            update_data.get("card_id", item.card_id), update_data.get("lang", item.lang),
            update_data.get("variant", item.variant),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for field, value in update_data.items():
        setattr(item, field, value)
    if requested_tag_pairs is not None:
        item.printing_detail_tags = get_or_create_printing_detail_tags(
            db,
            current_user.id,
            [display_name for display_name, _normalized_name in requested_tag_pairs],
            card_id=item.card_id, lang=item.lang, variant=item.variant,
        )

    if item.card_id != old_card_id:
        # A physical photo belongs to the old printing and must not silently
        # migrate to another language. Remove it only when this was the user's
        # final collection reference to that old card; otherwise the remaining
        # rows continue sharing it.
        db.flush()
        remaining_old_reference = db.query(CollectionItem.id).filter(
            CollectionItem.user_id == current_user.id,
            CollectionItem.card_id == old_card_id,
        ).first()
        if not remaining_old_reference:
            db.query(CollectionCardPhoto).filter(
                CollectionCardPhoto.user_id == current_user.id,
                CollectionCardPhoto.card_id == old_card_id,
            ).delete(synchronize_session=False)

    db.commit()
    db.refresh(item)
    return _annotate_collection_item(db, current_user, item)


def _remove_collection_items(db: Session, current_user: User, item_ids: list[int]):
    try:
        lock_user_card_allocations(db, current_user.id)
        items = owned_items(db, current_user, item_ids)
        detail = removal_conflicts(db, current_user, items)
        if detail:
            raise HTTPException(status_code=409, detail=detail)
        copies = sum(int(item.quantity or 0) for item in items)
        card_ids = {item.card_id for item in items if item.card_id is not None}
        for item in items:
            db.delete(item)
        db.flush()
        remaining_card_ids = {card_id for card_id, in db.query(CollectionItem.card_id).filter(
            CollectionItem.user_id == current_user.id, CollectionItem.card_id.in_(card_ids),
        ).distinct().all()}
        orphaned = card_ids - remaining_card_ids
        if orphaned:
            db.query(CollectionCardPhoto).filter(
                CollectionCardPhoto.user_id == current_user.id,
                CollectionCardPhoto.card_id.in_(orphaned),
            ).delete(synchronize_session=False)
        db.commit()
        return {"removed_ids": item_ids, "removed_entries": len(item_ids), "removed_copies": copies}
    except Exception:
        db.rollback()
        raise


@router.post('/bulk-delete', response_model=BulkRemoveResponse)
def bulk_remove_collection_items(
    request: BulkRemoveRequest,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    return _remove_collection_items(db, current_user, request.item_ids)


@router.post('/release-assignments')
def release_collection_assignments(
    request: ReleaseAssignmentsRequest,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    return release_confirmed_assignments(db, current_user, request)


@router.delete("/{item_id}")
def remove_from_collection(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _remove_collection_items(db, current_user, [item_id])
    return {"message": "Removed from collection"}



@router.get("/{item_id}/photo")
def get_collection_item_photo(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Serve the owner's own photo of a collected card.

    Authenticated and scoped to the owner, unlike /api/images — a photograph of
    a card is also a photograph of whatever it was lying on, and it is not part
    of the shared catalogue. That is also why this is not on the images router,
    which is mounted without authentication.

    `no-store` is intentional. Authenticated responses must never be replayed
    from a browser or proxy cache after another user signs into the same client.
    """
    entry = db.query(CollectionItem).filter(
        CollectionItem.id == item_id,
        CollectionItem.user_id == current_user.id,
    ).first()
    photo = db.query(CollectionCardPhoto).filter(
        CollectionCardPhoto.user_id == current_user.id,
        CollectionCardPhoto.card_id == entry.card_id,
    ).first() if entry else None
    if not photo:
        raise HTTPException(status_code=404, detail="No photo for this collection item")
    return Response(
        content=photo.data,
        media_type=photo.content_type or "image/jpeg",
        headers={
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "Vary": "Authorization, Cookie",
        },
    )


@router.post("/{item_id}/photo")
async def upload_collection_item_photo(
    item_id: int,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Attach a photo to a card already in the collection.

    The scanner keeps its photo automatically, but only from the moment the card
    is added — anything collected before that, or added by hand, or scanned and
    resolved earlier (resolve discards the photo) has no picture and no way to
    get one. This is that way.

    Not gated on the card lacking a catalogue scan: the endpoint stores what it
    is given, and the display rule that a catalogue scan wins lives in one place
    on the frontend. Uploading against a cached card simply has no visible
    effect, which is better than a confusing rejection.

    Also available for custom cards: their only other artwork slot
    (`image_url`) requires a public HTTPS URL, which isn't an option for
    someone who just wants to attach their own photo of a physical card that
    has no listing anywhere online.
    """
    entry = db.query(CollectionItem).filter(
        CollectionItem.id == item_id,
        CollectionItem.user_id == current_user.id,
    ).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Collection item not found")

    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    await file.close()
    try:
        data, content_type = normalize_photo(raw)
    except InvalidPhoto as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    photo = db.query(CollectionCardPhoto).filter(
        CollectionCardPhoto.user_id == current_user.id,
        CollectionCardPhoto.card_id == entry.card_id,
    ).first()
    if not photo:
        photo = CollectionCardPhoto(user_id=current_user.id, card_id=entry.card_id)
        db.add(photo)
    photo.data = data
    photo.content_type = content_type
    db.commit()
    return {"collection_item_id": entry.id, "bytes": len(data)}


@router.delete("/{item_id}/photo")
def delete_collection_item_photo(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Drop the owner's photo, falling back to reference artwork or the standard card back.

    Present because the photo is the user's own: whatever ended up in frame, they
    can take it back out without deleting the collection entry itself.
    """
    entry = db.query(CollectionItem).filter(
        CollectionItem.id == item_id,
        CollectionItem.user_id == current_user.id,
    ).first()
    photo = db.query(CollectionCardPhoto).filter(
        CollectionCardPhoto.user_id == current_user.id,
        CollectionCardPhoto.card_id == entry.card_id,
    ).first() if entry else None
    if not photo:
        raise HTTPException(status_code=404, detail="No photo for this collection item")
    db.delete(photo)
    db.commit()
    return {"message": "Photo removed"}


@router.get("/stats/summary")
def get_collection_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    price_field: str = Query(default="price_trend", description="Price field to use for value calculation"),
):
    """Get collection statistics."""
    items = db.query(CollectionItem).join(Card, Card.id == CollectionItem.card_id).options(
        joinedload(CollectionItem.card)
    ).filter(
        CollectionItem.user_id == current_user.id,
        visible_any_card_filter(db, current_user.id, "all"),
    ).all()

    total_cards = sum(item.quantity for item in items)
    unique_cards = len(set(item.card_id for item in items))
    price_field = normalize_price_field(price_field)
    total_value = sum(
        _get_item_price(item, price_field) * item.quantity
        for item in items
        if item.card
    )
    total_cost = sum(
        (item.purchase_price or 0) * item.quantity
        for item in items
    )

    return {
        "total_cards": total_cards,
        "unique_cards": unique_cards,
        "total_value": round(total_value, 2),
        "total_cost": round(total_cost, 2),
        "pnl": round(total_value - total_cost, 2),
    }
