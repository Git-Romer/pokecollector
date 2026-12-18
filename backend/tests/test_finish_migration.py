"""Exercise the additive startup SQL against a legacy binder schema."""
import ast
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path


class FinishMigrationTests(unittest.TestCase):
    def test_existing_entries_remain_any_finish(self):
        tree = ast.parse((Path(__file__).parents[1] / 'database.py').read_text())
        statements = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                      and isinstance(node.value, str) and node.value.startswith('ALTER TABLE ')
                      and 'ADD COLUMN IF NOT EXISTS required_variant ' in node.value]
        self.assertEqual(len(statements), 1)
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("CREATE TABLE binders(id INTEGER PRIMARY KEY); CREATE TABLE binder_cards(id INTEGER PRIMARY KEY, binder_id INTEGER, required_quantity INTEGER); INSERT INTO binders VALUES(1); INSERT INTO binder_cards VALUES(2,1,3);")
            # SQLite cannot parse IF NOT EXISTS for columns. This fixture verifies
            # data preservation, not native PostgreSQL migration idempotence.
            for sql in statements:
                db.execute(sql.replace('ADD COLUMN IF NOT EXISTS', 'ADD COLUMN'))
            self.assertEqual(db.execute('SELECT id,binder_id,required_quantity,required_variant FROM binder_cards').fetchone(), (2,1,3,None))
