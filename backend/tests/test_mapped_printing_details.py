import unittest
from unittest.mock import patch
from test_dynamic_printing_treatments import entry
import test_printing_detail_tags as legacy
from models import Card, Set

class MappedPrintingApiTests(unittest.TestCase):
    tearDown = legacy.PrintingDetailTagApiTests.tearDown
    _add = legacy.PrintingDetailTagApiTests._add
    def setUp(self):
        legacy.PrintingDetailTagApiTests.setUp(self)
        self.catalogue = [entry(profile, card="swsh10.5-052", lang="en") for profile in ["cosmos", "swholo"]]
        self.catalogue_patch = patch("services.printing_treatments._catalogue", return_value=self.catalogue)
        self.catalogue_patch.start()
        self.addCleanup(self.catalogue_patch.stop)
        self.db.add(Set(id="swsh10.5_en", tcg_set_id="swsh10.5", name="Pokemon GO", lang="en"))
        self.db.add(Card(id="swsh10.5-052_en", tcg_card_id="swsh10.5-052", name="Blissey", set_id="swsh10.5", lang="en"))
        self.db.commit()

    def test_exact_card_catalogue_and_legacy_name_are_distinct(self):
        response = self.client.get("/api/collection/printing-detail-options", params={"card_id":"swsh10.5-052_en", "lang":"en", "variant":"Holo"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([x["name"] for x in response.json()], ["Holo · Cosmos", "Holo · Striped"])
        legacy = self._add(["Holo · Cosmos"])
        self.assertEqual(legacy.status_code, 200, legacy.text)
        self.assertIsNone(legacy.json()["printing_details"][0].get("effect_key"))
        for lang, variant in [("de", "Holo"), ("en", "Reverse Holo"), ("en", "Normal")]:
            result = self.client.get("/api/collection/printing-detail-options", params={"card_id":"swsh10.5-052", "lang":lang, "variant":variant})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json(), [])

    def test_explicit_mapping_preserves_custom_tags_and_is_one_per_entry(self):
        def add(details, **overrides):
            body = {"card_id":"swsh10.5-052_en", "variant":"Holo", "lang":"en", "printing_details":details}
            return self.client.post("/api/collection/", json=body | overrides)
        custom = add(["Holo · Cosmos"])
        self.assertEqual(custom.status_code, 200, custom.text)
        mapped = add(["@holo/cosmos", "My tin"])
        self.assertEqual(mapped.status_code, 200, mapped.text)
        effect = mapped.json()['printing_effect']
        self.assertEqual(effect['value'], '@holo/cosmos')
        self.assertEqual(effect['foil_profile'], 'cosmos')
        self.assertNotIn('asset_sha256', effect)
        self.assertNotIn('candidate_key', effect)
        details = mapped.json()["printing_details"]
        self.assertEqual(details[0]["name"], "Holo · Cosmos")
        self.assertEqual(details[0]["effect_key"], "cosmos")
        self.assertEqual(details[0]["value"], "@holo/cosmos")
        self.assertNotEqual(mapped.json()["id"], custom.json()["id"])
        invalid = add(["@holo/cosmos", "@holo/striped"])
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertIn("one", invalid.json()["detail"])
        for overrides in [{"variant":"Normal"},{"lang":"de", "card_id":"swsh10.5-052_de"},{"card_id":"sv1-1_en"}]:
            invalid = add(["@holo/cosmos"], **overrides)
            self.assertEqual(invalid.status_code, 422, invalid.text)
        edited = self.client.put(f"/api/collection/{mapped.json()['id']}", json={"variant":"Normal"})
        self.assertEqual(edited.status_code, 422, edited.text)
        read = self.client.get("/api/collection/").json()
        self.assertEqual(len(read), 2)
        self.assertEqual(sum(row["quantity"] for row in read), 2)
        rename = self.client.put(f"/api/collection/printing-detail-tags/{details[0]['id']}",json={"name":"anything"})
        self.assertEqual(rename.status_code, 422, rename.text)

    def test_collection_filters_are_owner_scoped_and_preserve_unselected_entries(self):
        def add(details):
            response = self.client.post("/api/collection/",json={"card_id":"swsh10.5-052_en","variant":"Holo","printing_details":details})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["id"]
        plain = add([])
        custom = add(["cosmos"])
        mapped = add(["@holo/cosmos", "My tin"])
        def ids(**params):
            response = self.client.get("/api/collection/",params=params)
            self.assertEqual(response.status_code, 200, response.text)
            return {row["id"] for row in response.json()}
        self.assertEqual(ids(printing_detail_status="custom"), {custom, mapped})
        self.assertEqual(ids(printing_detail_status="unselected"), {plain, custom})
        self.assertEqual(ids(printing_detail="@holo/cosmos"), {mapped})
        self.assertEqual(ids(printing_detail="cosmos"), {custom})
        self.current_user = self.other
        self.assertEqual(ids(printing_detail_status="unselected"), set())

    def test_snapshot_models_retain_exact_mapped_binding(self):
        from models import ProductCard, ProductLedgerEntry, TradeItem
        from services.printing_detail_tags import get_or_create_printing_detail_tags
        from schemas import ProductCardResponse, ProductLedgerEntryResponse, TradeItemResponse
        tags = get_or_create_printing_detail_tags(self.db, self.owner.id, ['@holo/cosmos'],
            card_id='swsh10.5-052_en', lang='en', variant='Holo')
        for model in [ProductCard, ProductLedgerEntry, TradeItem]:
            item = model(card_id='swsh10.5-052_en', lang='en', variant='Holo')
            item.printing_detail_tags = tags
            self.assertEqual(item.printing_effect['foil_profile'], 'cosmos')
            item.lang = 'de'
            self.assertEqual(item.printing_effect['language'], 'de')
        for schema in [ProductCardResponse, ProductLedgerEntryResponse, TradeItemResponse]:
            self.assertIn('printing_effect', schema.model_fields)

    def test_new_language_availability_requires_publisher_data_not_app_card_code(self):
        params = dict(card_id='future-999_de', lang='de', variant='Holo')
        self.assertEqual(self.client.get('/api/collection/printing-detail-options', params=params).json(), [])
        self.catalogue.extend([entry('cosmos'), entry('swholo')])
        response = self.client.get('/api/collection/printing-detail-options', params=params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([o['value'] for o in response.json()], ['@holo/cosmos', '@holo/striped'])
        self.catalogue[:] = []
        self.assertEqual(self.client.get('/api/collection/printing-detail-options', params=params).json(), [])

    def test_unknown_availability_returns_503_without_rewriting_saved_tags(self):
        from services.holo_catalogue import CatalogueUnavailable
        self.catalogue_patch.stop()
        with patch('services.holo_catalogue.published_catalogue.entries', side_effect=CatalogueUnavailable('Synthetic outage')):
            response = self.client.get('/api/collection/printing-detail-options', params=dict(card_id='future-999_de', lang='de', variant='Holo'))
            self.assertEqual(response.status_code, 503)
            response = self.client.post('/api/collection/', json=dict(card_id='swsh10.5-052_en', variant='Holo', lang='en', printing_details=['@holo/cosmos']))
            self.assertEqual(response.status_code, 503)
            self.assertEqual(self.client.get('/api/collection/').json(), [])
