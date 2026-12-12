"""Dependency-free deployment contract checks for the automatic startup guard."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class StartupGuardContractTests(unittest.TestCase):
    def test_backend_guard_precedes_backup_and_migrations(self):
        tree = ast.parse((ROOT / 'backend/main.py').read_text())
        lifespan = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'lifespan')
        calls = {node.func.id: node for node in ast.walk(lifespan) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        guard = calls['validate_update_prerequisites']
        self.assertLess(guard.lineno, calls['maybe_create_pre_upgrade_backup'].lineno)
        self.assertLess(guard.lineno, calls['init_db'].lineno)
        runtime = next(kw.value for kw in guard.keywords if kw.arg == 'runtime')
        self.assertIsInstance(runtime, ast.Constant)
        self.assertEqual(ast.literal_eval(runtime), True)

    def test_cli_and_backend_use_same_canonical_guard(self):
        for path in ['backend/main.py', 'backend/services/update_preflight.py']:
            tree = ast.parse((ROOT / path).read_text())
            imports = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
            self.assertTrue(any(node.module == 'services.startup_checks' and any(a.name == 'validate_update_prerequisites' for a in node.names) for node in imports), path)

    def test_preflight_has_no_runtime_imports_or_host_wrapper(self):
        for path in ['backend/services/startup_checks.py', 'backend/services/update_preflight.py']:
            tree = ast.parse((ROOT / path).read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn(node.module, ['main', 'database', 'services.auth', 'services.scheduler'], path)
        self.assertFalse((ROOT / 'scripts/update.sh').exists())
        for path in ['README.md', 'docs/DEPLOYMENT.md', '.github/workflows/release.yml']:
            self.assertNotIn('update.sh', (ROOT / path).read_text())

    def test_compose_automatically_requires_isolated_check(self):
        compose = (ROOT / 'docker-compose.yml').read_text()
        backend = compose.split('  backend:\n', 1)[1].split('\n  update-check:\n', 1)[0]
        check = compose.split('\n  update-check:\n', 1)[1].split('\n  frontend:\n', 1)[0]
        self.assertIn('condition: service_completed_successfully', backend)
        self.assertIn('services.update_preflight', check)
        self.assertIn('environment: *backend-environment', check)
        self.assertIn('read_only: true', check)
        self.assertNotIn('volumes:', check)
        self.assertNotIn('ports:', check)


if __name__ == '__main__':
    unittest.main()
