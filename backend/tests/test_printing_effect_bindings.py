"""Pure offline checks: mapped ownership must bind the inspected source assets."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from services.printing_treatments import printing_effect_for, treatment_options


class PrintingEffectBindingTests(unittest.TestCase):
    def item(self, card_id, lang, variant, key):
        return SimpleNamespace(card_id=f'{card_id}_{lang}', lang=lang, variant=variant,
                               printing_detail_tags=[SimpleNamespace(effect_key=key)])

    def test_every_enabled_treatment_binds_exact_base_and_consumed_asset_hashes(self):
        docs = Path(__file__).resolve().parents[2] / 'docs'
        normalized = {r['candidateKey']: r['assets'] for r in json.loads(
            (docs / 'printing-treatment-normalized-assets.json').read_text())['entries']}
        rows = []
        for row in json.loads((docs / 'printing-treatment-evidence.json').read_text())['identities']:
            for candidate in row['candidates']:
                rows.append((row, candidate, candidate['proposed_printing_detail'][6:]))
        for row in json.loads((docs / 'reverse-printing-treatment-evidence.json').read_text())['identities']:
            rows.append((row, row, 'reverse-standard'))
        for identity, source, key in rows:
            with self.subTest(card=identity['card_id'], lang=identity['language'], key=key):
                item = self.item(identity['card_id'], identity['language'], identity['finish'], key)
                effect = printing_effect_for(item)
                self.assertIsNotNone(effect)
                self.assertEqual(effect['base_image_sha256'], source['base_sha256'])
                self.assertEqual(effect['candidate_key'], source['candidate_key'])
                roles = {'mask': 'mask.png'}
                if source['foil_profile'] == 'reverse':
                    roles['foilMap'] = 'foil-map.png'
                output = normalized[source['candidate_key']]
                for role, filename in roles.items():
                    self.assertEqual(output[role]['sourceSha256'], source['assets'][filename]['sha256'])
                    self.assertEqual((output[role]['width'], output[role]['height']), (600, 825))
                self.assertEqual(effect['asset_sha256'],
                                 {role: output[role]['sha256'] for role in roles})

    def test_returned_hashes_cannot_mutate_the_registry(self):
        item = self.item('swsh1-14', 'en', 'Holo', 'cosmos')
        effect = printing_effect_for(item)
        expected = effect['asset_sha256']['mask']
        effect['asset_sha256']['mask'] = '0' * 64
        self.assertEqual(printing_effect_for(item)['asset_sha256']['mask'], expected)

    def test_unresolved_ball_printings_have_neither_option_nor_effect(self):
        for key in ['pokeball', 'masterball']:
            self.assertIsNone(printing_effect_for(self.item('sv10.5b-001', 'en', 'Reverse Holo', key)))
            self.assertNotIn(key, [o['key'] for o in treatment_options('sv10.5b-001', 'en', 'Reverse Holo')])

    def test_wrong_language_and_wrong_finish_have_no_effect(self):
        self.assertIsNone(printing_effect_for(self.item('swsh1-14', 'de', 'Holo', 'cosmos')))
        self.assertIsNone(printing_effect_for(self.item('swsh1-14', 'en', 'Reverse Holo', 'cosmos')))


if __name__ == '__main__':
    unittest.main()
