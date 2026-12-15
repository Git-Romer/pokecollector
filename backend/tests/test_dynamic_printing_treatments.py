"""Synthetic offline contract fixtures, not a live publication report."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from services import printing_treatments as treatments


def entry(profile, card='future-999', lang='de', finish='holo'):
    return dict(cardId=card, language=lang, finish=finish, foilProfile=profile,
                baseImageSha256='a' * 64, revision=1,
                version='r1-00000000-0000-4000-8000-000000000001')


class DynamicPrintingTreatmentsTests(unittest.TestCase):
    def test_api_published_profiles_define_options_for_previously_unknown_card(self):
        rows = [entry('cosmos'), entry('swholo')]
        with patch.object(treatments, '_catalogue', return_value=rows, create=True):
            options = treatments.treatment_options('future-999_de', 'de', 'Holo')
        self.assertEqual([(o['value'], o['foil_profile']) for o in options],
                         [('@holo/cosmos', 'cosmos'), ('@holo/striped', 'swholo')])

    def test_zero_one_multiple_and_removed_options_come_only_from_api(self):
        rows = []
        with patch.object(treatments, '_catalogue', return_value=rows):
            options = lambda: treatments.treatment_options('future-999_de', 'de', 'Holo')
            self.assertEqual(options(), [])
            rows.append(entry('cosmos'))
            self.assertEqual([o['key'] for o in options()], ['cosmos'])
            rows.append(entry('swholo'))
            self.assertEqual([o['key'] for o in options()], ['cosmos', 'striped'])
            rows.pop(0)
            self.assertEqual([o['key'] for o in options()], ['striped'])
            rows.clear()
            self.assertEqual(options(), [])

    def test_language_finish_and_custom_text_do_not_select_another_effect(self):
        with patch.object(treatments, '_catalogue', return_value=[entry('cosmos')]):
            self.assertEqual(treatments.treatment_options('future-999_en', 'en', 'Holo'), [])
            self.assertEqual(treatments.treatment_options('future-999_de', 'de', 'Reverse Holo'), [])
            self.assertEqual(treatments.treatment_options('future-999_de', 'de', 'Normal'), [])
            treatments.validate_treatments(['Holo · Cosmos'], 'anything', 'en', 'Normal')


if __name__ == '__main__':
    unittest.main()
