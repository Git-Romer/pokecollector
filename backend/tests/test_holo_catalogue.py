import unittest
from services.holo_catalogue import PublishedCatalogue, CatalogueUnavailable


def payload():
    return {'schemaVersion': 1, 'entries': [dict(cardId='future-999', language='de',
        finish='holo', foilProfile='cosmos', baseImageSha256='a' * 64, revision=1,
        version='r1-00000000-0000-4000-8000-000000000001')]}


class PublishedCatalogueTests(unittest.TestCase):
    def test_snapshot_indexes_card_language_and_finish(self):
        source = PublishedCatalogue(reader=payload)
        rows = source.entries()
        self.assertEqual(rows.profiles_for('future-999', 'de', 'holo'), frozenset({'cosmos'}))
        self.assertEqual(rows.profiles_for('future-999', 'en', 'holo'), frozenset())

    def test_reads_publisher_once_per_metadata_ttl_then_refreshes(self):
        calls, now = [], [0]
        def read():
            calls.append(True)
            return payload()
        source = PublishedCatalogue(reader=read, clock=lambda: now[0], ttl=300)
        self.assertEqual(source.entries()[0]['cardId'], 'future-999')
        source.entries()
        self.assertEqual(len(calls), 1)
        now[0] = 301
        source.entries()
        self.assertEqual(len(calls), 2)

    def test_outage_is_unknown_and_strict_assignment_cannot_use_expired_availability(self):
        now, calls = [0], []
        def read():
            calls.append(True)
            if len(calls) > 1:
                raise CatalogueUnavailable('Synthetic publisher outage')
            return payload()
        source = PublishedCatalogue(reader=read, clock=lambda: now[0], ttl=300)
        self.assertEqual(len(source.entries()), 1)
        now[0] = 301
        self.assertEqual(source.entries(), ())
        with self.assertRaises(CatalogueUnavailable):
            source.entries(strict=True)
        self.assertEqual(len(calls), 2)

    def test_updated_publication_replaces_cached_snapshot_after_ttl(self):
        data, now = payload(), [0]
        source = PublishedCatalogue(reader=lambda: data, clock=lambda: now[0], ttl=300)
        first = source.entries()
        with self.assertRaises(TypeError):
            first[0]['foilProfile'] = 'swholo'
        data['entries'] = []
        self.assertEqual(len(source.entries()), 1)
        now[0] = 301
        self.assertEqual(source.entries(), ())


if __name__ == '__main__':
    unittest.main()
