import unittest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from database import Base
from models import User, Set, Card, Binder, BinderCard, CollectionItem, WishlistItem
from services.set_selection import SetSelectionRequest, add_set_selection


class SetSelectionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.user = User(username='selection-test', hashed_password='x', role='trainer', is_active=True)
        self.db.add(self.user)
        self.db.add(Set(id='sv1_en', tcg_set_id='sv1', name='Test set', lang='en'))
        self.db.add_all([Card(id=f'sv1-{i}_en', tcg_card_id=f'sv1-{i}', set_id='sv1', number=str(i), name=f'Card {i}', lang='en') for i in [1, 2]])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_selected_missing_cards_create_planned_binder_without_ownership(self):
        request = SetSelectionRequest(target='binder', new_binder={'name': 'My set', 'binder_type': 'wishlist'}, items=[{'card_id': 'sv1-1_en'}, {'card_id': 'sv1-2_en'}])
        result = add_set_selection(self.db, self.user, 'sv1_en', request)
        self.assertEqual(result['added'], 2)
        self.assertEqual(self.db.query(Binder).one().name, 'My set')
        self.assertEqual(self.db.query(BinderCard).count(), 2)
        self.assertEqual(self.db.query(CollectionItem).count(), 0)
        self.assertEqual(self.db.query(WishlistItem).count(), 0)

    def request(self, target='wishlist', **kwargs):
        return SetSelectionRequest(target=target, items=[{'card_id': 'sv1-1_en'}, {'card_id': 'sv1-2_en'}], **kwargs)

    def test_wishlist_only_selected_and_repeat_preserves_quantity_and_alerts(self):
        self.db.add(WishlistItem(user_id=self.user.id, card_id='sv1-1_en', quantity=5, price_alert_below=2))
        self.db.commit()
        for _ in range(2):
            add_set_selection(self.db, self.user, 'sv1_en', self.request())
        rows = self.db.query(WishlistItem).order_by(WishlistItem.card_id).all()
        self.assertEqual([(x.quantity, x.price_alert_below) for x in rows], [(5, 2), (1, None)])
        self.assertEqual(self.db.query(CollectionItem).count(), 0)

    def test_mixed_unavailable_cards_fail_without_creating_binder(self):
        from fastapi import HTTPException
        req = SetSelectionRequest(target='binder', new_binder={'name': 'My set', 'binder_type': 'wishlist'}, items=[{'card_id': 'sv1-1_en'}, {'card_id': 'missing'}, {'card_id': 'foreign'}])
        with self.assertRaises(HTTPException) as ctx:
            add_set_selection(self.db, self.user, 'sv1_en', req)
        self.assertFalse(ctx.exception.detail['changed'])
        self.assertEqual(len(ctx.exception.detail['blockers']), 2)
        self.assertEqual(self.db.query(Binder).count(), 0)
        self.assertEqual(self.db.query(BinderCard).count(), 0)

    def test_physical_binder_preserves_exact_copy_identity(self):
        owned = CollectionItem(card_id='sv1-1_en', user_id=self.user.id, quantity=2, variant='Reverse Holo', condition='LP', lang='en')
        self.db.add(owned)
        self.db.commit()
        req = SetSelectionRequest(target='binder', new_binder={'name': 'Physical', 'binder_type': 'collection'}, items=[{'card_id': owned.card_id, 'collection_item_id': owned.id}])
        result = add_set_selection(self.db, self.user, 'sv1_en', req)
        entry = self.db.query(BinderCard).one()
        self.assertEqual(entry.collection_item_id, owned.id)
        self.assertEqual(entry.required_quantity, 1)
        self.assertEqual((owned.quantity, owned.variant, owned.condition), (2, 'Reverse Holo', 'LP'))
        req = SetSelectionRequest(target='binder', binder_id=result['binder_id'], items=req.model_dump()['items'])
        self.assertEqual(add_set_selection(self.db, self.user, 'sv1_en', req)['skipped'], 1)

    def test_two_finishes_of_one_owned_card_can_be_selected_together(self):
        owned = [CollectionItem(card_id='sv1-1_en', user_id=self.user.id, quantity=1,
                                variant=variant, condition='NM', lang='en')
                 for variant in ['Normal', 'Reverse Holo']]
        self.db.add_all(owned)
        self.db.commit()
        req = SetSelectionRequest(target='binder', new_binder={'name': 'Both finishes', 'binder_type': 'collection'},
                                  items=[{'card_id': item.card_id, 'collection_item_id': item.id} for item in owned])
        result = add_set_selection(self.db, self.user, 'sv1_en', req)
        self.assertEqual(result['added'], 2)
        self.assertEqual({entry.collection_item_id for entry in self.db.query(BinderCard)}, {item.id for item in owned})
        self.assertEqual([item.quantity for item in owned], [1, 1])

    def test_planned_binder_can_require_two_distinct_finishes(self):
        req = SetSelectionRequest(target='binder', new_binder={
            'name': 'Finish plan', 'binder_type': 'wishlist',
        }, items=[{'card_id': 'sv1-1_en', 'variant': variant} for variant in ['Normal', 'Reverse Holo']])
        result = add_set_selection(self.db, self.user, 'sv1_en', req)
        self.assertEqual(result['added'], 2)
        self.assertEqual({row.required_variant for row in self.db.query(BinderCard)}, {'Normal', 'Reverse Holo'})
        self.assertEqual(self.db.query(CollectionItem).count(), 0)

    def test_planned_finish_quantities_survive_review(self):
        req = SetSelectionRequest(target='binder', new_binder={
            'name': 'Quantities', 'binder_type': 'wishlist',
        }, items=[{'card_id': 'sv1-1_en', 'variant': 'Normal', 'quantity': 2},
                  {'card_id': 'sv1-1_en', 'variant': 'Reverse Holo', 'quantity': 3}])
        add_set_selection(self.db, self.user, 'sv1_en', req)
        self.assertEqual({row.required_variant: row.required_quantity for row in self.db.query(BinderCard)},
                         {'Normal': 2, 'Reverse Holo': 3})

    def test_allocated_copy_blocks_entire_batch(self):
        from fastapi import HTTPException
        old = Binder(name='Other', binder_type='collection', user_id=self.user.id)
        owned = [CollectionItem(card_id=f'sv1-{i}_en', user_id=self.user.id, quantity=1, lang='en') for i in [1, 2]]
        self.db.add_all([old, *owned]); self.db.flush()
        self.db.add(BinderCard(binder_id=old.id, card_id=owned[1].card_id, collection_item_id=owned[1].id, required_quantity=1)); self.db.commit()
        req = SetSelectionRequest(target='binder', new_binder={'name': 'New', 'binder_type': 'collection'}, items=[{'card_id': x.card_id, 'collection_item_id': x.id} for x in owned])
        with self.assertRaises(HTTPException) as ctx:
            add_set_selection(self.db, self.user, 'sv1_en', req)
        self.assertEqual(ctx.exception.detail['blockers'][0]['reason'], 'no_unallocated_copies')
        self.assertEqual(self.db.query(Binder).count(), 1)
        self.assertEqual(self.db.query(BinderCard).count(), 1)

    def test_foreign_binder_is_not_accessible(self):
        from fastapi import HTTPException
        other = User(username='other', hashed_password='x', role='trainer', is_active=True)
        self.db.add(other); self.db.flush()
        binder = Binder(name='Private name', user_id=other.id, binder_type='wishlist')
        self.db.add(binder); self.db.commit()
        with self.assertRaises(HTTPException) as ctx:
            add_set_selection(self.db, self.user, 'sv1_en', self.request('binder', binder_id=binder.id))
        self.assertNotIn('Private name', str(ctx.exception.detail))
        self.assertEqual(self.db.query(BinderCard).count(), 0)

    def test_new_binder_retry_with_key_does_not_duplicate(self):
        import json
        req = self.request('binder', new_binder={'name': 'My set', 'binder_type': 'wishlist'})
        headers = {'Idempotency-Key': 'selection-test-key-123456'}
        original = add_set_selection(self.db, self.user, 'sv1_en', req, headers=headers)
        replay = add_set_selection(self.db, self.user, 'sv1_en', req, headers=headers)
        self.assertEqual(json.loads(replay.body), original)
        self.assertEqual(self.db.query(Binder).count(), 1)

    def test_commit_failure_rolls_back_binder_and_entries(self):
        from unittest.mock import patch
        with patch.object(self.db, 'commit', side_effect=RuntimeError('injected')):
            with self.assertRaises(RuntimeError):
                add_set_selection(self.db, self.user, 'sv1_en', self.request('binder', new_binder={'name': 'New', 'binder_type': 'wishlist'}))
        self.assertEqual(self.db.query(Binder).count(), 0)
        self.assertEqual(self.db.query(BinderCard).count(), 0)

    def test_empty_duplicate_oversize_and_invalid_destinations_are_rejected(self):
        from pydantic import ValidationError
        for payload in [
            {'target': 'wishlist', 'items': []},
            {'target': 'wishlist', 'items': [{'card_id': 'a'}] * 2},
            {'target': 'wishlist', 'items': [{'card_id': str(i)} for i in range(501)]},
            {'target': 'binder', 'items': [{'card_id': 'a'}]},
            {'target': 'wishlist', 'binder_id': 1, 'items': [{'card_id': 'a'}]},
            {'target': 'binder', 'binder_id': 1, 'new_binder': {'name': 'x', 'binder_type': 'wishlist'}, 'items': [{'card_id': 'a'}]},
        ]:
            with self.subTest(payload=str(payload)[:120]), self.assertRaises(ValidationError):
                SetSelectionRequest(**payload)


    def test_wrong_set_and_language_are_blocked_atomically(self):
        from fastapi import HTTPException
        self.db.add_all([
            Card(id='other-1_en', set_id='other', name='Other set', number='1', lang='en'),
            Card(id='sv1-1_de', set_id='sv1', name='German', number='1', lang='de'),
        ])
        self.db.commit()
        req = SetSelectionRequest(target='wishlist', items=[{'card_id': 'sv1-1_en'}, {'card_id': 'other-1_en'}, {'card_id': 'sv1-1_de'}])
        with self.assertRaises(HTTPException) as ctx:
            add_set_selection(self.db, self.user, 'sv1_en', req)
        self.assertEqual({x['card_id'] for x in ctx.exception.detail['blockers']}, {'other-1_en', 'sv1-1_de'})
        self.assertEqual(self.db.query(WishlistItem).count(), 0)

    def test_foreign_owned_copy_cannot_be_allocated(self):
        from fastapi import HTTPException
        other = User(username='copy-owner', hashed_password='x', role='trainer', is_active=True)
        self.db.add(other); self.db.flush()
        owned = CollectionItem(card_id='sv1-1_en', user_id=other.id, quantity=1, lang='en')
        self.db.add(owned); self.db.commit()
        req = SetSelectionRequest(target='binder', new_binder={'name': 'New', 'binder_type': 'collection'}, items=[{'card_id': owned.card_id, 'collection_item_id': owned.id}])
        with self.assertRaises(HTTPException) as ctx:
            add_set_selection(self.db, self.user, 'sv1_en', req)
        self.assertEqual(ctx.exception.detail['blockers'][0]['reason'], 'choose_owned_copy')
        self.assertEqual(self.db.query(Binder).count(), 0)

    def test_planned_binder_preserves_existing_quantities(self):
        binder = Binder(name='Plan', binder_type='wishlist', user_id=self.user.id)
        self.db.add(binder); self.db.flush()
        self.db.add(BinderCard(binder_id=binder.id, card_id='sv1-1_en', required_quantity=4))
        self.db.commit()
        result = add_set_selection(self.db, self.user, 'sv1_en', self.request('binder', binder_id=binder.id))
        self.assertEqual((result['added'], result['skipped']), (1, 1))
        self.assertEqual(self.db.query(BinderCard).filter(BinderCard.card_id == 'sv1-1_en').one().required_quantity, 4)

    def test_decks_are_not_accepted_as_binder_destinations(self):
        from fastapi import HTTPException
        binder = Binder(name='Deck', binder_type='deck', user_id=self.user.id)
        self.db.add(binder); self.db.commit()
        with self.assertRaises(HTTPException) as ctx:
            add_set_selection(self.db, self.user, 'sv1_en', self.request('binder', binder_id=binder.id))
        self.assertEqual(ctx.exception.detail['blockers'][0]['reason'], 'unsupported_binder_type')
        self.assertEqual(self.db.query(BinderCard).count(), 0)

    def test_owned_copy_payload_is_rejected_for_wishlist(self):
        from fastapi import HTTPException
        req = SetSelectionRequest(target='wishlist', items=[{'card_id': 'sv1-1_en', 'collection_item_id': 1}])
        with self.assertRaises(HTTPException) as ctx:
            add_set_selection(self.db, self.user, 'sv1_en', req)
        self.assertEqual(ctx.exception.detail['blockers'][0]['reason'], 'owned_copy_not_applicable')
        self.assertEqual(self.db.query(WishlistItem).count(), 0)

    def test_reused_key_cannot_change_payload(self):
        from fastapi import HTTPException
        headers = {'Idempotency-Key': 'selection-mismatch-123456'}
        add_set_selection(self.db, self.user, 'sv1_en', self.request(), headers=headers)
        req = self.request('binder', new_binder={'name': 'Should not exist', 'binder_type': 'wishlist'})
        with self.assertRaises(HTTPException) as ctx:
            add_set_selection(self.db, self.user, 'sv1_en', req, headers=headers)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.detail['code'], 'idempotency_key_reused')
        self.assertEqual(self.db.query(Binder).count(), 0)