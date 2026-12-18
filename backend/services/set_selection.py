"""Atomic, owner-scoped set selection additions. No catalogue fetching or ownership creation."""
from typing import Literal
from pydantic import BaseModel, Field, model_validator
from fastapi import HTTPException
from models import Binder, BinderCard, Card, CollectionItem, Set, WishlistItem
from services.binder_allocations import lock_user_card_allocations, collection_binder_allocation_counts
from services.card_visibility import visible_any_card_filter, visible_set_filter
from services.card_list_names import normalize_card_list_name
from services.idempotency import begin_idempotent, fingerprint_json, replay_response
from services.collection_variants import CollectionVariant


class SelectionItem(BaseModel):
    card_id: str = Field(min_length=1, max_length=255)
    collection_item_id: int | None = Field(default=None, gt=0, strict=True)
    variant: CollectionVariant | None = None
    quantity: int = Field(default=1, ge=1, le=99, strict=True)


class SelectionBinder(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    binder_type: Literal['collection', 'wishlist']


class SetSelectionRequest(BaseModel):
    target: Literal['wishlist', 'binder']
    items: list[SelectionItem] = Field(min_length=1, max_length=500)
    binder_id: int | None = Field(default=None, gt=0, strict=True)
    new_binder: SelectionBinder | None = None

    @model_validator(mode='after')
    def validate_selection(self):
        identities = [(item.card_id, item.collection_item_id, item.variant) for item in self.items]
        if len(set(identities)) != len(identities):
            raise ValueError('Select each card or exact owned item only once')
        owned_ids = [item.collection_item_id for item in self.items if item.collection_item_id is not None]
        if len(set(owned_ids)) != len(owned_ids):
            raise ValueError('Select each exact owned item only once')
        if self.target == 'wishlist' and (self.binder_id or self.new_binder):
            raise ValueError('Wishlist additions do not take a binder')
        if self.target == 'binder' and bool(self.binder_id) == bool(self.new_binder):
            raise ValueError('Choose an existing binder or provide a new binder')
        return self


def _blocked(blockers):
    raise HTTPException(status_code=409, detail={
        'changed': False, 'code': 'set_selection_blocked',
        'message': 'Nothing was added. Resolve the listed cards and try again.',
        'blockers': blockers,
    })


def add_set_selection(db, user, set_id: str, request: SetSelectionRequest, headers=None):
    """Preserve reviewed quantities and finishes; keep existing entries unchanged."""
    try:
        idem = begin_idempotent(db, user, headers, scope='sets.selection',
            fingerprint=fingerprint_json('sets.selection', {'set_id': set_id, **request.model_dump(mode='json')}))
        if idem.replay is not None:
            return replay_response(idem.replay)
        lock_user_card_allocations(db, user.id)
        set_obj = db.query(Set).filter(Set.id == set_id, visible_set_filter(db, user.id, 'all')).first()
        if not set_obj:
            _blocked([{'set_id': set_id, 'reason': 'not_found_or_not_accessible'}])
        binder = None
        if request.binder_id:
            binder = db.query(Binder).filter(Binder.id == request.binder_id, Binder.user_id == user.id).with_for_update().first()
            if not binder:
                _blocked([{'binder_id': request.binder_id, 'reason': 'not_found_or_not_accessible'}])
            if (binder.binder_type or 'collection') not in ('collection', 'wishlist'):
                _blocked([{'binder_id': binder.id, 'reason': 'unsupported_binder_type'}])
        binder_type = (binder.binder_type or 'collection') if binder else request.new_binder.binder_type if request.new_binder else None
        planned = request.target == 'binder' and binder_type == 'wishlist'
        for selected in request.items:
            if selected.variant is not None and not planned:
                _blocked([{'card_id': selected.card_id, 'reason': 'finish_not_applicable'}])
            if request.target == 'wishlist' and selected.quantity != 1:
                _blocked([{'card_id': selected.card_id, 'reason': 'finish_not_applicable'}])
        ids = [item.card_id for item in request.items]
        cards = {card.id: card for card in db.query(Card).filter(
            Card.id.in_(ids), Card.set_id == (set_obj.tcg_set_id or set_obj.id),
            Card.lang == (set_obj.lang or 'en'), visible_any_card_filter(db, user.id, 'all'),
        ).all()}
        blockers = [{'card_id': card_id, 'reason': 'not_found_or_not_accessible'} for card_id in ids if card_id not in cards]
        physical = request.target == 'binder' and binder_type == 'collection'
        owned = {}
        existing = {}
        if physical:
            item_ids = [item.collection_item_id for item in request.items if item.collection_item_id]
            owned = {item.id: item for item in db.query(CollectionItem).filter(
                CollectionItem.id.in_(item_ids), CollectionItem.user_id == user.id,
            ).order_by(CollectionItem.id).with_for_update().all()}
            allocated = collection_binder_allocation_counts(db, user.id, item_ids)
            if binder:
                existing = {entry.collection_item_id: entry for entry in db.query(BinderCard).filter(BinderCard.binder_id == binder.id).all()}
            for selected in request.items:
                if selected.card_id not in cards:
                    continue
                item = owned.get(selected.collection_item_id)
                if not item or item.card_id != selected.card_id:
                    blockers.append({'card_id': selected.card_id, 'collection_item_id': selected.collection_item_id, 'reason': 'choose_owned_copy'})
                elif item.id in existing and int(existing[item.id].required_quantity or 1) < selected.quantity:
                    blockers.append({'card_id': selected.card_id, 'reason': 'existing_quantity_too_small'})
                elif item.id not in existing and int(item.quantity or 0) - allocated.get(item.id, 0) < selected.quantity:
                    blockers.append({'card_id': selected.card_id, 'collection_item_id': item.id, 'reason': 'no_unallocated_copies'})
        else:
            for selected in request.items:
                if selected.collection_item_id is not None:
                    blockers.append({'card_id': selected.card_id, 'reason': 'owned_copy_not_applicable'})
            if request.target == 'wishlist':
                existing = {entry.card_id: entry for entry in db.query(WishlistItem).filter(WishlistItem.user_id == user.id, WishlistItem.card_id.in_(ids)).all()}
            elif binder:
                existing = {(entry.card_id, entry.required_variant) if planned else entry.card_id: entry for entry in db.query(BinderCard).filter(BinderCard.binder_id == binder.id, BinderCard.card_id.in_(ids)).all()}
        if blockers:
            _blocked(blockers)
        if request.new_binder:
            binder = Binder(name=normalize_card_list_name(request.new_binder.name), binder_type=binder_type, user_id=user.id, color='#EE1515')
            db.add(binder)
            db.flush()
        added, skipped = [], []
        for selected in request.items:
            key = selected.collection_item_id if physical else (selected.card_id, selected.variant) if planned else selected.card_id
            if key in existing:
                skipped.append(selected.card_id)
                continue
            if request.target == 'wishlist':
                db.add(WishlistItem(user_id=user.id, card_id=selected.card_id, quantity=1))
            else:
                db.add(BinderCard(binder_id=binder.id, card_id=selected.card_id,
                    collection_item_id=selected.collection_item_id if physical else None, required_quantity=selected.quantity,
                    required_variant=selected.variant if planned else None))
            added.append(selected.card_id)
        result = {'added': len(added), 'skipped': len(skipped), 'added_card_ids': added,
                  'skipped_card_ids': skipped, 'binder_id': binder.id if binder else None}
        idem.record(db, 200, result)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
