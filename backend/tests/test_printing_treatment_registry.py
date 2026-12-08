"""Offline exact-identity checks for the researched Malie holo pairs."""
import json
from pathlib import Path
import unittest

from services.printing_treatments import COMPATIBILITY, treatment_options, validate_treatments


VERIFIED_ENGLISH_HOLOS = (
    'swsh10.5-052', 'swsh10.5-055', 'swsh1-14', 'swsh1-34', 'swsh1-76',
    'swsh10-045', 'swsh12-036', 'swsh2-54', 'swsh2-95', 'swsh3-63',
    'swsh3-105', 'swsh4-48', 'swsh4-60', 'swsh4-129', 'swsh5-82',
    'swsh6-98', 'swsh7-60', 'swsh7-63', 'swsh7-82', 'swsh7-93',
    'swsh7-124', 'swsh8-130', 'swsh8-161', 'swsh9-037',
)


class PrintingTreatmentRegistryTests(unittest.TestCase):
    def test_every_registry_identity_has_exact_source_evidence(self):
        evidence_path = Path(__file__).resolve().parents[2] / 'docs' / 'printing-treatment-evidence.json'
        evidence = json.loads(evidence_path.read_text())['identities']
        identities = {(r['card_id'], r['language'], r['finish']) for r in evidence}
        self.assertEqual(len(evidence), len(identities))
        self.assertEqual(identities, {k for k in COMPATIBILITY if k[2] == 'Holo'})
        self.assertEqual({r['card_id'] for r in evidence}, set(VERIFIED_ENGLISH_HOLOS))
        for row in evidence:
            self.assertTrue(row['references'])
            self.assertEqual({c['source_metadata']['_foil_effect'] for c in row['candidates']},
                             {'SwHolo', 'Cosmos'})
            for candidate in row['candidates']:
                self.assertEqual(candidate['source_metadata']['_foil_mask'], 'Holo')
                self.assertEqual(len(candidate['source_sha256']), 64)
                self.assertTrue(candidate['provenance'])
                for source in candidate['provenance']:
                    self.assertIn('/en/', source['sameLanguageBaseImageUrl'])
                    self.assertIn('/' + row['card_id'].split('-')[0] + '/',
                                  source['sameLanguageBaseImageUrl'])

    def test_researched_english_pairs_have_separate_cosmos_and_striped_options(self):
        for card_id in VERIFIED_ENGLISH_HOLOS:
            with self.subTest(card_id=card_id):
                options = treatment_options(card_id + '_en', 'en', 'Holo')
                self.assertEqual([(o['value'], o['foil_profile']) for o in options],
                                 [('@holo/cosmos', 'cosmos'), ('@holo/striped', 'swholo')])

    def test_registry_does_not_infer_other_languages_or_finishes(self):
        for card_id in VERIFIED_ENGLISH_HOLOS:
            for lang, variant in [('de', 'Holo'), ('fr', 'Holo'),
                                  ('en', 'Normal'), ('en', 'Reverse Holo')]:
                with self.subTest(card_id=card_id, lang=lang, variant=variant):
                    self.assertEqual(treatment_options(card_id, lang, variant), [])

    def test_disputed_english_appletun_and_snowflake_pairs_remain_unmapped(self):
        for card_id in ['swsh2-23', 'swsh2-55', 'swsh6-45', 'swsh6-46']:
            self.assertEqual(treatment_options(card_id, 'en', 'Holo'), [])
            with self.assertRaises(ValueError):
                validate_treatments(['@holo/cosmos'], card_id, 'en', 'Holo')

    def test_one_mapped_tag_rule_still_applies_to_expanded_registry(self):
        for card_id in VERIFIED_ENGLISH_HOLOS:
            validate_treatments(['@holo/cosmos', 'Tin'], card_id, 'en', 'Holo')
            with self.assertRaises(ValueError):
                validate_treatments(['@holo/cosmos', '@holo/striped'], card_id, 'en', 'Holo')

    def test_unresolved_reverse_patterns_are_not_registered(self):
        for lang in ['en', 'de']:
            for card_id in ['sv10.5w-001', 'sv10.5b-001', 'sv10.5w-079']:
                options = treatment_options(card_id, lang, 'Reverse Holo')
                self.assertEqual([o['value'] for o in options], ['@holo/reverse-standard'])
                for value in ['@holo/pokeball', '@holo/masterball']:
                    with self.assertRaises(ValueError):
                        validate_treatments([value], card_id, lang, 'Reverse Holo')


if __name__ == '__main__':
    unittest.main()
