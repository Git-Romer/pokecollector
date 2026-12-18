import unittest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from database import Base
from models import Binder, BinderCard, Card, CollectionItem, Set, User
from api.binders import add_card_to_binder, get_binder_cards


class PlannedFinishTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.user = User(username='finish-owner', hashed_password='x', role='trainer', is_active=True)
        self.card = Card(id='sv1-1_en', set_id='sv1', name='Example', number='1', lang='en')
        self.db.add_all([self.user, self.card, Set(id='sv1_en', tcg_set_id='sv1', name='Set', lang='en')])
        self.db.flush()
        self.binder = Binder(name='Plan', binder_type='wishlist', user_id=self.user.id)
        self.db.add(self.binder)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_gallery_retains_holo_identity_and_artwork_provenance(self):
        self.card.tcg_card_id = 'sv1-1'
        self.card.image_source_lang = 'de'
        self.db.add(BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=2, required_variant='Holo'))
        self.db.commit()
        result = get_binder_cards(self.binder.id, price_field='price_trend', current_user=self.user, db=self.db)
        row = result['cards'][0]
        for source in [row, row['card']]:
            self.assertEqual(source['tcg_card_id'], 'sv1-1')
            self.assertEqual(source['lang'], 'en')
            self.assertEqual(source['image_source_lang'], 'de')

    def test_one_owned_copy_cannot_complete_legacy_and_specific_entries(self):
        self.db.add(CollectionItem(card_id=self.card.id, user_id=self.user.id, quantity=1, variant='Normal', lang='en'))
        self.db.add_all([BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=1),
                         BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=1, required_variant='Normal')])
        self.db.commit()
        result = get_binder_cards(self.binder.id, price_field='price_trend', current_user=self.user, db=self.db)
        self.assertEqual((result['owned_count'], result['missing_count']), (1, 1))

    def test_csv_export_preserves_required_finish(self):
        import asyncio
        from api.binders import export_binder_csv
        self.db.add(BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=2, required_variant='Reverse Holo'))
        self.db.commit()
        response = export_binder_csv(self.binder.id, current_user=self.user, db=self.db)
        async def collect():
            return ''.join([chunk async for chunk in response.body_iterator])
        import csv, io
        row = list(csv.DictReader(io.StringIO(asyncio.run(collect()))))[0]
        self.assertEqual(row['variant'], 'Reverse Holo')
        self.assertEqual(row['required_quantity'], '2')

    def test_planned_deck_csv_import_keeps_finishes(self):
        self.binder.binder_type = 'deck'
        self.db.commit()
        self.test_csv_import_keeps_separate_finish_quantities()

    def test_planned_deck_binder_add_adapter_keeps_finishes(self):
        self.binder.binder_type = 'deck'
        self.db.commit()
        self.test_adding_later_preserves_separate_finish_requirements()

    def test_csv_import_keeps_separate_finish_quantities(self):
        import asyncio, io
        from fastapi import UploadFile
        from api.binders import import_binder_csv, BINDER_CSV_COLUMNS
        import csv
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=BINDER_CSV_COLUMNS)
        writer.writeheader()
        for variant, quantity in [('Normal', 2), ('Reverse Holo', 3)]:
            writer.writerow({'set_code': 'sv1', 'number': '1', 'lang': 'en', 'variant': variant, 'required_quantity': quantity})
        result = asyncio.run(import_binder_csv(self.binder.id,
            UploadFile(filename='plan.csv', file=io.BytesIO(output.getvalue().encode())), current_user=self.user, db=self.db))
        self.assertEqual(result['failed'], 0, result)
        self.assertEqual({row.required_variant: row.required_quantity for row in self.db.query(BinderCard)},
                         {'Normal': 2, 'Reverse Holo': 3})

    def test_conversion_allocates_each_requested_finish_without_changing_stock(self):
        from api.binders import convert_wishlist_binder_to_collection
        rows = []
        for variant in ['Normal', 'Reverse Holo']:
            item = CollectionItem(card_id=self.card.id, user_id=self.user.id, quantity=3, variant=variant, lang='en')
            rows.append(item)
            self.db.add(item)
            self.db.add(BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=2, required_variant=variant))
        self.db.commit()
        convert_wishlist_binder_to_collection(self.binder.id, current_user=self.user, db=self.db)
        self.assertEqual(self.binder.binder_type, 'collection')
        self.assertEqual({row.collection_item_id for row in self.db.query(BinderCard)}, {row.id for row in rows})
        self.assertEqual([row.quantity for row in rows], [3, 3])
        self.assertTrue(all(row.required_variant is None for row in self.db.query(BinderCard)))

    def test_conversion_merges_legacy_and_exact_allocations_of_one_owned_row(self):
        from api.binders import convert_wishlist_binder_to_collection
        item = CollectionItem(card_id=self.card.id, user_id=self.user.id, quantity=3, variant='Normal', lang='en')
        self.db.add(item)
        for variant in (None, 'Normal'):
            self.db.add(BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=1, required_variant=variant))
        self.db.commit()
        result = convert_wishlist_binder_to_collection(self.binder.id, current_user=self.user, db=self.db)
        row = self.db.query(BinderCard).one()
        self.assertEqual((row.collection_item_id, row.required_quantity, row.required_variant), (item.id, 2, None))
        self.assertEqual(result['allocated_copies'], 2)
        self.assertEqual(item.quantity, 3)

    def test_adding_later_preserves_separate_finish_requirements(self):
        for variant in ['Normal', 'Reverse Holo']:
            add_card_to_binder(self.binder.id, self.card.id, variant=variant, current_user=self.user, db=self.db)
        self.assertEqual({row.required_variant for row in self.db.query(BinderCard)}, {'Normal', 'Reverse Holo'})

    def test_conversion_cannot_substitute_a_different_finish(self):
        from api.binders import convert_wishlist_binder_to_collection
        from fastapi import HTTPException
        self.db.add(BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=1, required_variant='Reverse Holo'))
        self.db.add(CollectionItem(card_id=self.card.id, user_id=self.user.id, quantity=5, variant='Normal', lang='en'))
        self.db.commit()
        with self.assertRaises(HTTPException):
            convert_wishlist_binder_to_collection(self.binder.id, current_user=self.user, db=self.db)
        self.assertEqual(self.binder.binder_type, 'wishlist')
        self.assertIsNone(self.db.query(BinderCard).one().collection_item_id)

    def test_switch_does_not_merge_different_finish_requirements(self):
        from unittest.mock import patch
        from api.binders import switch_binder_entry_card
        from schemas import BinderCardSwitch
        target = Card(id='sv1-2_en', set_id='sv1', name='Equivalent', number='2', lang='en', playable_fingerprint='same')
        self.card.playable_fingerprint = 'same'
        self.db.add(target)
        source = BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=2, required_variant='Reverse Holo')
        normal = BinderCard(binder_id=self.binder.id, card_id=target.id, required_quantity=3, required_variant='Normal')
        self.db.add_all([source, normal])
        self.db.commit()
        with patch('api.binders._ensure_card_gameplay_data', side_effect=lambda db, card: card):
            switch_binder_entry_card(self.binder.id, source.id, BinderCardSwitch(card_id=target.id), current_user=self.user, db=self.db)
        self.assertEqual({row.required_variant: row.required_quantity for row in self.db.query(BinderCard)}, {'Normal': 3, 'Reverse Holo': 2})

    def test_wrong_finish_does_not_complete_the_plan(self):
        self.db.add(BinderCard(binder_id=self.binder.id, card_id=self.card.id, required_quantity=1, required_variant='Reverse Holo'))
        self.db.add(CollectionItem(card_id=self.card.id, user_id=self.user.id, quantity=5, variant='Normal', lang='en'))
        self.db.commit()
        result = get_binder_cards(self.binder.id, price_field='price_trend', current_user=self.user, db=self.db)
        self.assertEqual(result['owned_count'], 0)
        self.assertEqual(result['missing_count'], 1)
        self.assertEqual(result['cards'][0]['variant'], 'Reverse Holo')