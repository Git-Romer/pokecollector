"""The registry defines global names, not individual card permissions."""
import unittest
from unittest.mock import patch
from services import printing_treatments as service
from test_dynamic_printing_treatments import entry

class PrintingTreatmentRegistryTests(unittest.TestCase):
    def test_legacy_tag_values_keep_their_global_meaning(self):
        for key, profile in [('cosmos','cosmos'), ('striped','swholo'), ('reverse-standard','reverse')]:
            self.assertEqual(service.TREATMENTS[key]['foil_profile'], profile)
        self.assertFalse(hasattr(service, 'COMPATIBILITY'))
        self.assertFalse(hasattr(service, '_source_bindings'))

    def test_validation_uses_published_availability_and_preserves_custom_names(self):
        with patch.object(service, '_catalogue', return_value=[entry('cosmos')]):
            service.validate_treatments(['@holo/cosmos', 'My tin'], 'future-999_de', 'de', 'Holo')
            service.validate_treatments(['Holo · Cosmos'], 'anything', 'de', 'Normal')
            with self.assertRaises(ValueError):
                service.validate_treatments(['@holo/striped'], 'future-999_de', 'de', 'Holo')
            with self.assertRaises(ValueError):
                service.validate_treatments(['@holo/cosmos','@holo/striped'], 'future-999_de', 'de', 'Holo')
