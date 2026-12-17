"""Real small-pool acceptance for artwork transport, not mocked commits."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from database import Base
from models import Card, ImageCache, Set
from services import artwork_backfill, card_artwork


class ArtworkConnectionLifetimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = create_engine(
            'sqlite:///' + str(Path(self.tmp.name) / 'pool.sqlite'),
            poolclass=QueuePool, pool_size=1, max_overflow=0, pool_timeout=0.1,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        self.db.add(Set(id='sv1_en', tcg_set_id='sv1', name='Test', lang='en'))
        self.db.add(Card(id='sv1-1_en', tcg_card_id='sv1-1', set_id='sv1', lang='en',
                         name='Test', images_large='https://assets.example.test/high.webp'))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmp.cleanup()

    def assert_transport_has_no_connection(self):
        self.assertEqual(self.engine.pool.checkedout(), 0)
        with self.Session() as unrelated:
            self.assertEqual(unrelated.execute(text('SELECT 1')).scalar_one(), 1)

    def test_deleted_set_during_failed_fetch_is_reported_without_expired_row_access(self):
        set_obj = self.db.get(Set, 'sv1_en')
        def fetch(*args):
            with self.Session() as concurrent:
                concurrent.query(Set).filter(Set.id == 'sv1_en').delete()
                concurrent.commit()
            raise RuntimeError('provider unavailable')
        with mock.patch.object(artwork_backfill.pokemon_api, 'get_set_card_briefs', side_effect=fetch):
            result = artwork_backfill.sweep_set(self.db, set_obj)
        self.assertTrue(result['failed'])
        self.assertEqual(result['set_id'], 'sv1_en')
        self.assertEqual(result['cards_updated'], 0)

    def test_run_continues_when_selected_set_disappears_during_failure(self):
        def sweep(db, set_obj):
            set_id = set_obj.id
            db.commit()
            with self.Session() as concurrent:
                concurrent.query(Set).filter(Set.id == set_id).delete()
                concurrent.commit()
            raise RuntimeError('concurrent deletion')
        with mock.patch.object(artwork_backfill, 'sweep_set', side_effect=sweep):
            result = artwork_backfill.run_artwork_sweep(db=self.db, force=True)
        self.assertEqual(result['sets_failed'], 1)
        self.assertFalse(artwork_backfill.is_sweep_running())

    def test_warmer_session_creation_failure_is_best_effort(self):
        with mock.patch.object(card_artwork, 'SessionLocal', side_effect=RuntimeError('pool unavailable')):
            self.assertFalse(card_artwork.warm_card_artwork('sv1-1_en'))

    def test_warmer_returns_connection_before_transport_and_saves_bytes(self):
        def transport(request):
            self.assert_transport_has_no_connection()
            return httpx.Response(200, content=b'artwork', headers={'content-type': 'image/webp'})
        with httpx.Client(transport=httpx.MockTransport(transport)) as client:
            with mock.patch.object(card_artwork, '_client', client):
                self.assertTrue(card_artwork.warm_card_artwork('sv1-1_en', db=self.db))
        self.assertEqual(self.db.query(ImageCache).one().data, b'artwork')

    def test_sweep_returns_connection_before_provider_and_persists_artwork(self):
        card = self.db.get(Card, 'sv1-1_en')
        card.images_large = None
        self.db.commit()
        set_obj = self.db.get(Set, 'sv1_en')
        def fetch(*args):
            self.assert_transport_has_no_connection()
            return [{'id': 'sv1-1', 'image': 'https://assets.example.test/sv1/1'}]
        with mock.patch.object(artwork_backfill.pokemon_api, 'get_set_card_briefs', side_effect=fetch):
            result = artwork_backfill.sweep_set(self.db, set_obj)
        self.assertFalse(result['failed'])
        self.assertEqual(result['cards_updated'], 1)
        self.assertEqual(self.db.get(Card, 'sv1-1_en').images_large,
                         'https://assets.example.test/sv1/1/high.webp')
