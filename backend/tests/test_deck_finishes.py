"""Finish requirements through the real Deck handlers and synthetic SQLite."""
import unittest
from tests import test_decks_api as deck_fixtures
from api.decks import (add_deck_entry, get_deck, duplicate_deck, convert_deck_to_real,
                       convert_deck_to_planned, update_deck_entry, delete_deck_entry)
from models import BinderCard
from schemas import DeckEntryCreate, DeckEntryUpdate
from fastapi import HTTPException


class DeckFinishTests(unittest.TestCase):
    setUp = deck_fixtures.DeckApiTests.setUp
    tearDown = deck_fixtures.DeckApiTests.tearDown
    _own = deck_fixtures.DeckApiTests._own
    _create = deck_fixtures.DeckApiTests._create

    def add(self, deck, variant, quantity=1):
        return add_deck_entry(deck.id, DeckEntryCreate(card_id=self.card.id,
            variant=variant, required_quantity=quantity), self.user, self.db)

    def test_create_add_and_reload_preserves_separate_finishes(self):
        deck = self._create()
        self.add(deck, 'Normal', 2)
        self.add(deck, 'Reverse Holo')
        result = get_deck(deck.id, self.user, self.db)
        self.assertEqual(len(result.entries), 2)
        self.assertEqual({row.variant: row.required_quantity for row in result.entries},
                         {'Normal': 2, 'Reverse Holo': 1})
        self.assertEqual(result.current_card_count, 3)

    def test_real_deck_direct_add_reserves_only_matching_finishes(self):
        deck = self._create(binder_type='physical_deck')
        self._own(self.card.id, 2, 'Normal')
        self._own(self.card.id, 1, 'Reverse Holo')
        self.add(deck, 'Normal', 2)
        result = self.add(deck, 'Reverse Holo')
        self.assertEqual({row.variant: row.allocated_quantity for row in result.entries}, {'Normal': 2, 'Reverse Holo': 1})
        with self.assertRaises(HTTPException) as failure:
            self.add(deck, 'Reverse Holo')
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(get_deck(deck.id, self.user, self.db).current_card_count, 3)

    def test_wrong_finish_stays_missing_and_conversion_refuses_it(self):
        deck = self._create()
        self._own(self.card.id, 3, 'Normal')
        self.add(deck, 'Reverse Holo')
        result = get_deck(deck.id, self.user, self.db)
        self.assertEqual(result.missing_copy_count, 1)
        self.assertEqual(result.entries[0].available_quantity, 0)
        with self.assertRaises(HTTPException) as failure:
            convert_deck_to_real(deck.id, self.user, self.db)
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(get_deck(deck.id, self.user, self.db).binder_type, 'deck')

    def test_exact_and_legacy_requirements_share_stock_and_keep_finishes_on_duplicate(self):
        deck = self._create()
        self._own(self.card.id, 1, 'Reverse Holo')
        self.add(deck, None)
        self.add(deck, 'Reverse Holo')
        result = get_deck(deck.id, self.user, self.db)
        self.assertEqual(result.missing_copy_count, 1)
        self.assertEqual({row.variant: row.available_quantity for row in result.entries}, {None: 0, 'Reverse Holo': 1})
        ownership = next(check for check in result.validation.checks if check.code == 'ownership')
        self.assertEqual(ownership.details['missing'], 1)
        copied = duplicate_deck(deck.id, self.user, self.db)
        self.assertEqual({row.variant for row in copied.entries}, {None, 'Reverse Holo'})

    def test_binder_adapter_edit_and_removal_preserve_other_finish_allocations(self):
        from api.binders import update_binder_entry, remove_binder_entry
        from schemas import BinderCardUpdate
        deck = self._create()
        self._own(self.card.id, 3, 'Normal')
        self._own(self.card.id, 2, 'Reverse Holo')
        self.add(deck, 'Normal', 2)
        self.add(deck, 'Reverse Holo')
        result = convert_deck_to_real(deck.id, self.user, self.db)
        normal = next(row for row in result.entries if row.variant == 'Normal')
        update_binder_entry(deck.id, normal.id, BinderCardUpdate(required_quantity=1), self.user, self.db)
        result = get_deck(deck.id, self.user, self.db)
        self.assertEqual({row.variant: row.allocated_quantity for row in result.entries}, {'Normal': 1, 'Reverse Holo': 1})
        remove_binder_entry(deck.id, normal.id, self.user, self.db)
        self.assertEqual(get_deck(deck.id, self.user, self.db).entries[0].allocated_quantity, 1)

    def test_bulk_removal_releases_only_selected_finish(self):
        from services.card_list_removal import remove_card_list_entries
        deck = self._create()
        self._own(self.card.id, 2, 'Normal')
        self._own(self.card.id, 2, 'Reverse Holo')
        self.add(deck, 'Normal')
        self.add(deck, 'Reverse Holo')
        result = convert_deck_to_real(deck.id, self.user, self.db)
        normal = next(row for row in result.entries if row.variant == 'Normal')
        remove_card_list_entries(self.db, self.user.id, deck.id, [normal.id], deck=True)
        remaining = get_deck(deck.id, self.user, self.db).entries
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0].variant, 'Reverse Holo')
        self.assertEqual(remaining[0].allocated_quantity, 1)
        self.assertEqual({row.variant for row in remaining[0].allocated_prints}, {'Reverse Holo'})

    def test_exact_and_legacy_can_allocate_copies_from_the_same_owned_row(self):
        deck = self._create()
        self._own(self.card.id, 3, 'Normal')
        self.add(deck, None)
        self.add(deck, 'Normal', 2)
        result = convert_deck_to_real(deck.id, self.user, self.db)
        self.assertEqual({row.variant: row.allocated_quantity for row in result.entries}, {None: 1, 'Normal': 2})
        normal = next(row for row in result.entries if row.variant == 'Normal')
        result = delete_deck_entry(deck.id, normal.id, self.user, self.db)
        self.assertEqual(result.entries[0].allocated_quantity, 1)
        self.assertIsNone(result.entries[0].variant)

    def test_allocation_identity_still_rejects_duplicate_generic_and_exact_rows(self):
        from sqlalchemy.exc import IntegrityError
        deck = self._create()
        item = self._own(self.card.id, 4, 'Normal')
        for variant in (None, 'Normal'):
            self.db.add(BinderCard(binder_id=deck.id, card_id=self.card.id,
                collection_item_id=item.id, required_quantity=1, required_variant=variant))
            self.db.commit()
            with self.assertRaises(IntegrityError):
                with self.db.begin_nested():
                    self.db.add(BinderCard(binder_id=deck.id, card_id=self.card.id,
                        collection_item_id=item.id, required_quantity=1, required_variant=variant))
                    self.db.flush()

    def test_conversion_and_edit_delete_only_affect_the_selected_finish(self):
        deck = self._create()
        self._own(self.card.id, 3, 'Normal')
        self._own(self.card.id, 2, 'Reverse Holo')
        self.add(deck, 'Normal', 2)
        self.add(deck, 'Reverse Holo')
        result = convert_deck_to_real(deck.id, self.user, self.db)
        self.assertEqual(len(result.entries), 2)
        for entry in result.entries:
            self.assertEqual({row.variant for row in entry.allocated_prints}, {entry.variant})
            self.assertEqual(entry.allocated_quantity, entry.required_quantity)
        normal = next(row for row in result.entries if row.variant == 'Normal')
        update_deck_entry(deck.id, normal.id, DeckEntryUpdate(required_quantity=1), self.user, self.db)
        result = delete_deck_entry(deck.id, normal.id, self.user, self.db)
        self.assertEqual(len(result.entries), 1)
        self.assertEqual(result.entries[0].variant, 'Reverse Holo')
        self.assertEqual(result.entries[0].allocated_quantity, 1)
        result = convert_deck_to_planned(deck.id, self.user, self.db)
        self.assertEqual(result.entries[0].variant, 'Reverse Holo')
        self.assertFalse(any(row.collection_item_id for row in self.db.query(BinderCard).filter_by(binder_id=deck.id)))
