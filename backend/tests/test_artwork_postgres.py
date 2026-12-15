"""Opt-in PostgreSQL upgrade test; never uses the application's database URL."""
import ast
import os
from pathlib import Path
import unittest
from sqlalchemy import create_engine, inspect, text


@unittest.skipUnless(os.environ.get('POKECOLLECTOR_PREFLIGHT_TEST_DATABASE_URL'), 'isolated PostgreSQL URL not provided')
class ArtworkPostgresUpgradeTests(unittest.TestCase):
    def test_artwork_columns_upgrade_twice_without_changing_existing_set(self):
        engine = create_engine(os.environ['POKECOLLECTOR_PREFLIGHT_TEST_DATABASE_URL'])
        try:
            with engine.begin() as conn:
                conn.execute(text('CREATE TABLE sets (id TEXT PRIMARY KEY, name TEXT NOT NULL)'))
                conn.execute(text("INSERT INTO sets VALUES ('legacy_en', 'Preserved set')"))
            source = ast.parse((Path(__file__).parents[1] / 'database.py').read_text())
            function = next(n for n in source.body if isinstance(n, ast.FunctionDef) and n.name == '_run_migrations')
            assignment = next(n for n in function.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'migrations' for t in n.targets))
            statements = [ast.literal_eval(n) for n in assignment.value.elts if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith('ALTER TABLE sets ADD COLUMN IF NOT EXISTS artwork_')]
            self.assertEqual(len(statements), 2)
            for _ in range(2):
                with engine.begin() as conn:
                    for statement in statements:
                        conn.execute(text(statement))
            columns = {c['name']: c for c in inspect(engine).get_columns('sets')}
            self.assertTrue(columns['artwork_checked_at']['nullable'])
            with engine.connect() as conn:
                row = conn.execute(text('SELECT id, name, artwork_checked_at, artwork_check_attempts FROM sets')).one()
                self.assertEqual(tuple(row), ('legacy_en', 'Preserved set', None, 0))
        finally:
            with engine.begin() as conn:
                conn.execute(text('DROP TABLE IF EXISTS sets'))
            engine.dispose()
