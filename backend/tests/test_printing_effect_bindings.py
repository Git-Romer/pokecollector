"""Global selection hints must not become a bundled publisher catalogue."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from services.printing_treatments import printing_effect_for

class PrintingEffectBindingTests(unittest.TestCase):
    def item(self, keys=('cosmos',), variant='Holo', lang='de'):
        return SimpleNamespace(card_id='future-999_'+lang, lang=lang, variant=variant,
                               printing_detail_tags=[SimpleNamespace(effect_key=k) for k in keys])

    def test_hint_works_for_any_identity_without_network_or_bundled_hashes(self):
        with patch('services.printing_treatments._catalogue', side_effect=AssertionError('serialization fetched')):
            effect = printing_effect_for(self.item())
        self.assertEqual(effect['value'], '@holo/cosmos')
        self.assertEqual(effect['language'], 'de')
        self.assertNotIn('asset_sha256', effect)
        self.assertNotIn('base_image_sha256', effect)
        self.assertNotIn('candidate_key', effect)

    def test_no_or_multiple_mappings_have_no_selection_hint(self):
        for keys in [(), ('cosmos', 'striped'), ('unknown',)]:
            self.assertIsNone(printing_effect_for(self.item(keys)))

    def test_normal_is_not_an_animated_finish(self):
        self.assertIsNone(printing_effect_for(self.item(variant='Normal')))
