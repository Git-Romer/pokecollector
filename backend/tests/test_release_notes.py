import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from api.auth import get_current_user
from api import releases
from services.github_releases import parse_release


class ReleaseNotesTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(releases.router, prefix="/api/releases")
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
        self.client = TestClient(app)
        self.version = patch("api.releases.read_app_version", return_value="1.64.0")
        self.version.start()
        self.addCleanup(self.version.stop)
        body = '## Release notes\n\n- A useful update.\n\n## Technical changelog\n\nFull Changelog\nDB-first data serving'
        entries = [parse_release({'tag_name': 'v' + version, 'body': body}) for version in ['99.0.0', '1.64.0', '1.63.2', '1.17.0']]
        self.provider = patch('api.releases.release_cache.get', return_value=entries)
        self.mock_provider = self.provider.start()
        self.addCleanup(self.provider.stop)

    def test_lists_github_notes_newest_first_and_no_future_versions(self):
        response = self.client.get("/api/releases/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["current_version"], "1.64.0")
        self.assertEqual(data["releases"][0]["version"], "1.64.0")
        for entry in data["releases"]:
            self.assertLessEqual(releases.version_key(entry["version"]), (1, 64, 0))
            self.assertEqual(entry["highlights"], {"en": ["A useful update."]})
            self.assertEqual(set(entry["notes"]), {"en"})
            self.assertEqual(entry["url"], f"https://github.com/Git-Romer/pokecollector/releases/tag/v{entry['version']}")

    def test_since_returns_only_unseen_releases(self):
        data = self.client.get("/api/releases/?since=1.63.2").json()
        self.assertEqual([entry["version"] for entry in data["releases"]], ["1.64.0"])
        self.assertEqual(self.client.get("/api/releases/?since=1.64.0").json()["releases"], [])

    def test_reports_missing_current_release_without_fabricating_notes(self):
        self.mock_provider.return_value = []
        data = self.client.get('/api/releases/').json()
        self.assertEqual(data['releases'], [])
        self.assertFalse(data['current_release_available'])

    def test_invalid_since_is_rejected(self):
        for invalid in ["1.64", "v1.64.0", "../../not-a-version", "1.64.0-beta"]:
            self.assertEqual(self.client.get("/api/releases/", params={"since": invalid}).status_code, 422)

    def test_does_not_expose_notes_for_a_newer_unloaded_release(self):
        with patch("api.releases.read_app_version", return_value="1.63.2"):
            entries = self.client.get("/api/releases/").json()["releases"]
            self.assertEqual(entries[0]["version"], "1.63.2")
            self.assertTrue(all(releases.version_key(entry["version"]) <= (1, 63, 2) for entry in entries))

    def test_includes_full_published_history_not_only_recent_highlights(self):
        entries = self.client.get("/api/releases/").json()["releases"]
        by_version = {entry["version"]: entry for entry in entries}
        self.assertIn("1.17.0", by_version)
        self.assertIn("Full Changelog", by_version["1.63.2"]["notes"]["en"])
        self.assertIn("DB-first data serving", by_version["1.17.0"]["notes"]["en"])
        self.assertEqual(len(entries), len(by_version))

    def test_router_requires_the_existing_current_user_dependency(self):
        route = next(route for route in releases.router.routes if route.path == "/")
        self.assertIn(get_current_user, [dependency.call for dependency in route.dependant.dependencies])


if __name__ == "__main__":
    unittest.main()
