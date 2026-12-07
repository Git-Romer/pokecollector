import asyncio
import csv
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from api import binders as binders_api
from api import export as export_api
from models import Binder, BinderCard, User
from services.csv_safety import csv_safe_cell, csv_unguard_cell


async def _read_stream(response):
    parts = []
    async for chunk in response.body_iterator:
        parts.append(chunk.encode("utf-8") if isinstance(chunk, str) else chunk)
    return b"".join(parts)


class CsvSafeCellTests(unittest.TestCase):
    def test_formula_triggering_text_is_prefixed(self):
        self.assertEqual(csv_safe_cell("=1+1"), "'=1+1")
        self.assertEqual(csv_safe_cell('=HYPERLINK("https://x")'), '\'=HYPERLINK("https://x")')
        self.assertEqual(csv_safe_cell("+1+1"), "'+1+1")
        self.assertEqual(csv_safe_cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(csv_safe_cell("-cmd|'/C calc'!A0"), "'-cmd|'/C calc'!A0")

    def test_leading_whitespace_does_not_bypass_the_guard(self):
        self.assertEqual(csv_safe_cell("\t-cmd"), "'\t-cmd")
        self.assertEqual(csv_safe_cell("\r=1+1"), "'\r=1+1")
        self.assertEqual(csv_safe_cell("\n=1+1"), "'\n=1+1")
        self.assertEqual(csv_safe_cell(" =1+1"), "' =1+1")

    def test_numbers_and_plain_text_are_unchanged(self):
        self.assertEqual(csv_safe_cell(12), 12)
        self.assertEqual(csv_safe_cell(-3.5), -3.5)
        self.assertEqual(csv_safe_cell(0), 0)
        self.assertIs(csv_safe_cell(True), True)
        self.assertEqual(csv_safe_cell("Pikachu"), "Pikachu")
        self.assertEqual(csv_safe_cell("25"), "25")
        self.assertEqual(csv_safe_cell(None), "")


class CsvUnguardCellTests(unittest.TestCase):
    def test_guarded_cells_round_trip_through_the_import_path(self):
        for original in ("-1st Edition", "=X", "+1", "@Tag", "\t-1", "\r=1", "\n+1"):
            with self.subTest(original=original):
                self.assertEqual(csv_unguard_cell(csv_safe_cell(original)), original)

    def test_only_one_leading_apostrophe_is_removed(self):
        self.assertEqual(csv_unguard_cell("'-1st"), "-1st")
        self.assertEqual(csv_unguard_cell("''-1st"), "''-1st")

    def test_plain_text_is_unchanged(self):
        self.assertEqual(csv_unguard_cell("Pikachu"), "Pikachu")
        self.assertEqual(csv_unguard_cell("'Pikachu"), "'Pikachu")
        self.assertIsNone(csv_unguard_cell(None))


class _ExportQuery:
    def __init__(self, rows):
        self.rows = rows

    def join(self, *args, **kwargs):
        return self

    def options(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def all(self):
        return self.rows


class _ExportDatabase:
    def __init__(self, rows):
        self.rows = rows

    def query(self, _model):
        return _ExportQuery(self.rows)


class CollectionCsvInjectionTests(unittest.TestCase):
    def _export_rows(self, card, item):
        db = _ExportDatabase([item])
        with patch("api.export.get_exchange_rate", create=True, return_value={"rate": 1.0}), \
             patch("api.export.visible_any_card_filter", return_value=True), \
             patch("api.export.effective_market_price", return_value=10.0):
            response = export_api.export_csv(
                currency="EUR",
                exchange_rate=1.0,
                db=db,
                current_user=User(id=1),
            )
        body = asyncio.run(_read_stream(response)).decode("utf-8-sig")
        return list(csv.reader(io.StringIO(body)))

    def test_custom_card_named_as_a_formula_is_neutralised(self):
        card = SimpleNamespace(
            id="custom-1",
            name="=1+1",
            set_ref=SimpleNamespace(name="@CUSTOM"),
            number="-1",
            rarity="",
        )
        item = SimpleNamespace(
            card_id="custom-1",
            card=card,
            variant="Normal",
            purchase_price=-2.5,
            quantity=1,
            condition="Near Mint",
            lang="en",
            printing_detail_tags=[],
            added_at=None,
        )
        rows = self._export_rows(card, item)

        self.assertEqual(rows[1][1], "'=1+1")
        self.assertEqual(rows[1][2], "'@CUSTOM")
        self.assertEqual(rows[1][3], "'-1")
        # Numeric cells are untouched, including a negative price.
        self.assertEqual(rows[1][5], "1")
        self.assertEqual(rows[1][10], "-2.5")

    def test_ordinary_names_are_exported_verbatim(self):
        card = SimpleNamespace(
            id="base1-4",
            name="Pikachu",
            set_ref=SimpleNamespace(name="Base Set"),
            number="4",
            rarity="Rare",
        )
        item = SimpleNamespace(
            card_id="base1-4",
            card=card,
            variant="Holo",
            purchase_price=12.0,
            quantity=2,
            condition="Near Mint",
            lang="en",
            printing_detail_tags=[],
            added_at=None,
        )
        rows = self._export_rows(card, item)

        self.assertEqual(rows[1][1], "Pikachu")
        self.assertEqual(rows[1][2], "Base Set")
        self.assertEqual(rows[1][3], "4")


class _BinderQuery:
    def __init__(self, first_result=None, all_result=None):
        self._first = first_result
        self._all = all_result if all_result is not None else []

    def join(self, *args, **kwargs):
        return self

    def options(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def first(self):
        return self._first

    def all(self):
        return self._all


class _BinderDatabase:
    def __init__(self, binder, rows):
        self.binder = binder
        self.rows = rows

    def query(self, model):
        if model is Binder:
            return _BinderQuery(first_result=self.binder)
        if model is BinderCard:
            return _BinderQuery(all_result=self.rows)
        return _BinderQuery()


class BinderCsvInjectionTests(unittest.TestCase):
    def test_binder_export_neutralises_formula_text(self):
        card = SimpleNamespace(
            set_ref=SimpleNamespace(abbreviation="=SET"),
            set_id="set-1",
            number="-1",
            lang="en",
        )
        entry = SimpleNamespace(
            card=card,
            required_quantity=2,
            collection_item=SimpleNamespace(
                variant="+Holo",
                condition="@NM",
                printing_detail_tags=[SimpleNamespace(name="=Tag")],
            ),
            collection_item_id=7,
        )
        db = _BinderDatabase(SimpleNamespace(binder_type="deck", id=3), [entry])

        with patch("api.binders.visible_any_card_filter", return_value=True), \
             patch("api.binders._deck_plan_query", side_effect=lambda query, _type: query):
            response = binders_api.export_binder_csv(
                binder_id=3,
                current_user=User(id=1),
                db=db,
            )

        body = asyncio.run(_read_stream(response)).decode("utf-8")
        rows = list(csv.DictReader(io.StringIO(body)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["set_code"], "'=SET")
        self.assertEqual(rows[0]["number"], "'-1")
        self.assertEqual(rows[0]["variant"], "'+Holo")
        self.assertEqual(rows[0]["condition"], "'@NM")
        self.assertEqual(rows[0]["printing_details"], "'=Tag")
        self.assertEqual(rows[0]["required_quantity"], "2")
        self.assertEqual(rows[0]["collection_item_id"], "7")


if __name__ == "__main__":
    unittest.main()
