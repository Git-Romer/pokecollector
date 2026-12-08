"""Offline exact-source coverage for ordinary reverse printings."""
import json
from pathlib import Path
import unittest
from services.printing_treatments import COMPATIBILITY, treatment_options, validate_treatments
from services.printing_details import normalize_printing_details


class ReversePrintingTreatmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads((Path(__file__).resolve().parents[2] / 'docs' /
                               'reverse-printing-treatment-evidence.json').read_text())['identities']

    def test_exact_inventory_matches_registry_and_source_metadata(self):
        identities = {(r['card_id'], r['language'], r['finish']) for r in self.rows}
        self.assertEqual(len(self.rows), 320)
        self.assertEqual(len(identities), 320)
        self.assertEqual(identities, {k for k in COMPATIBILITY if k[2] == 'Reverse Holo'})
        for row in self.rows:
            self.assertEqual(row['source_metadata'], {'_foil_mask': 'REVERSE', '_foil_effect': 'FLAT_SILVER'})
            for source in row['provenance']:
                self.assertTrue(source['sourceId'].endswith('_ph'))
                self.assertIn('/' + row['language'] + '/', source['sameLanguageBaseImageUrl'])

    def test_each_identity_has_only_standard_and_uses_native_reverse_profile(self):
        for row in self.rows:
            with self.subTest(card=row['card_id'], lang=row['language']):
                opts = treatment_options(row['card_id'] + '_' + row['language'], row['language'], 'Reverse Holo')
                self.assertEqual([(o['value'], o['foil_profile'], o['name']) for o in opts],
                                 [('@holo/reverse-standard', 'reverse', 'Reverse Holo · Standard')])
                validate_treatments(['@holo/reverse-standard', 'Binder'], row['card_id'], row['language'], 'Reverse Holo')

    def test_other_languages_main_finishes_and_ball_patterns_are_not_inferred(self):
        for row in self.rows:
            for lang, finish in [('fr', 'Reverse Holo'), (row['language'], 'Holo'), (row['language'], 'Normal')]:
                self.assertEqual(treatment_options(row['card_id'], lang, finish), [])
            for tag in ['@holo/pokeball', '@holo/masterball', '@holo/cosmos']:
                with self.assertRaises(ValueError):
                    validate_treatments([tag], row['card_id'], row['language'], 'Reverse Holo')

    def test_unlisted_cards_are_not_enabled_by_set_number_range(self):
        self.assertEqual(treatment_options('sv10.5w-999', 'en', 'Reverse Holo'), [])
        self.assertEqual(treatment_options('sv10.5b-999', 'de', 'Reverse Holo'), [])
        self.assertEqual(treatment_options('sv01-001', 'en', 'Reverse Holo'), [])

    def test_reserved_identity_stays_distinct_from_custom_display_name(self):
        self.assertEqual(normalize_printing_details(['@holo/reverse-standard']),
                         [('@holo/reverse-standard', '@holo/reverse-standard')])
        self.assertNotEqual(normalize_printing_details(['Reverse Holo · Standard'])[0][1],
                            '@holo/reverse-standard')
        with self.assertRaises(ValueError):
            validate_treatments(['@holo/reverse-standard', '@holo/cosmos'], 'sv10.5w-001', 'en', 'Reverse Holo')
