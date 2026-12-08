"""Reverse options follow the same publisher-driven rule as Holo options."""
import unittest
from unittest.mock import patch
from services.printing_treatments import treatment_options, validate_treatments
from test_dynamic_printing_treatments import entry

class ReversePrintingTreatmentsTests(unittest.TestCase):
    def test_standard_reverse_is_available_only_when_the_api_publishes_it(self):
        with patch('services.printing_treatments._catalogue', return_value=[entry('reverse', finish='reverse')]):
            self.assertEqual([o['value'] for o in treatment_options('future-999_de','de','Reverse Holo')], ['@holo/reverse-standard'])
            self.assertEqual(treatment_options('future-999_de','de','Holo'), [])
            for key in ['pokeball','masterball']:
                with self.assertRaises(ValueError):
                    validate_treatments(['@holo/'+key], 'future-999_de','de','Reverse Holo')
        with patch('services.printing_treatments._catalogue', return_value=[]):
            self.assertEqual(treatment_options('future-999_de','de','Reverse Holo'), [])
