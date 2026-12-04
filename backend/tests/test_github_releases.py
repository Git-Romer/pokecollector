import json
from pathlib import Path
import tempfile
import unittest
import httpx
from services.github_releases import GitHubReleases, parse_release, version_key

BODY = '## Release notes\n\n- A useful improvement.\n\n## Technical changelog\n\n* Details by @someone\n\n**Full Changelog**: https://github.com/Git-Romer/pokecollector/compare/v1.0.0...v1.1.0'
def release(tag='v1.64.0', **extra):
    return dict(tag_name=tag, body=BODY, draft=False, prerelease=False, published_at='2026-12-03T00:00:00Z', **extra)

class GitHubReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'cache.json'
        self.now = 1000

    def cache(self, handler):
        return GitHubReleases(self.path, transport=httpx.MockTransport(handler), clock=lambda: self.now)

    def test_extracts_english_highlights_and_preserves_full_original_notes(self):
        entry = parse_release(release())
        self.assertEqual(entry['highlights'], {'en': ['A useful improvement.']})
        self.assertEqual(entry['notes']['en'], BODY)
        self.assertNotIn('de', entry['notes'])
        self.assertEqual(entry['version'], '1.64.0')
        self.assertIsNone(parse_release({**release(), 'draft': True}))
        self.assertIsNone(parse_release({**release(), 'prerelease': True}))
        self.assertIsNone(parse_release(release('v1.65.0-beta')))

    def test_version_components_are_bounded_ascii_decimal_numbers(self):
        self.assertEqual(version_key('1.64.0'), (1, 64, 0))
        for invalid in ['0' * 33 + '.1.0', '١.2.3', '1.2.3\n', '1.2', '1.2.3.4', '1.2.x']:
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                version_key(invalid)
        self.assertIsNone(parse_release(release('v' + '0' * 33 + '.1.0')))

    def test_empty_published_body_does_not_invent_release_highlights(self):
        entry = parse_release({**release(), 'body': ''})
        self.assertEqual(entry['highlights']['en'], [])

    def test_legacy_notes_use_english_bullets_without_losing_credits(self):
        entry = parse_release({**release(), 'body': '## Changes\n* Existing fix by @someone\n\n**Full Changelog**: link'})
        self.assertEqual(entry['highlights']['en'], ['Existing fix by @someone'])
        self.assertIn('Full Changelog', entry['notes']['en'])

    def test_fetches_all_pages_once_and_keeps_a_restart_cache(self):
        calls = []
        def handler(request):
            calls.append(request)
            self.assertEqual(request.url.host, 'api.github.com')
            self.assertNotIn('authorization', request.headers)
            page = int(request.url.params['page'])
            return httpx.Response(200, json=[release(f'v1.0.{i}') for i in range(100)] if page == 1 else [release()], headers={'ETag': f'"page{page}"'})
        cache = self.cache(handler)
        self.assertEqual(len(cache.get('1.64.0')), 101)
        self.assertEqual(len(cache.get('1.64.0')), 101)
        self.assertEqual(len(calls), 2)
        restarted = self.cache(lambda _: self.fail('Fresh persisted cache should not fetch'))
        self.assertEqual(len(restarted.get('1.64.0')), 101)

    def test_revalidates_each_page_and_reflects_historical_edits(self):
        state = {'edited': False}
        def handler(request):
            if not state['edited']:
                return httpx.Response(200, json=[release()], headers={'ETag': '"old"'})
            self.assertEqual(request.headers['if-none-match'], '"old"')
            return httpx.Response(200, json=[{**release(), 'body': BODY.replace('useful', 'corrected')}], headers={'ETag': '"new"'})
        cache = self.cache(handler)
        cache.get('1.64.0')
        self.now += 3601
        state['edited'] = True
        self.assertEqual(cache.get('1.64.0')[0]['highlights']['en'], ['A corrected improvement.'])

    def test_not_modified_uses_cached_body(self):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(200, json=[release()], headers={'ETag': '"same"'}) if len(calls) == 1 else httpx.Response(304)
        cache = self.cache(handler)
        before = cache.get('1.64.0')
        self.now += 3601
        self.assertEqual(cache.get('1.64.0'), before)
        self.assertEqual(calls[-1].headers['if-none-match'], '"same"')

    def test_outage_and_partial_refresh_preserve_last_good_cache_with_backoff(self):
        state = {'fail': False}
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(503) if state['fail'] else httpx.Response(200, json=[release()])
        cache = self.cache(handler)
        before = cache.get('1.64.0')
        state['fail'] = True
        self.now += 3601
        self.assertEqual(cache.get('1.64.0'), before)
        self.assertEqual(cache.get('1.64.0'), before)
        self.assertEqual(len(calls), 2)
        self.assertEqual(json.loads(self.path.read_text())['pages'][0]['items'][0]['version'], '1.64.0')

    def test_second_page_failure_never_commits_a_partial_refresh(self):
        state = {'refresh': False}
        def handler(request):
            if not state['refresh']:
                return httpx.Response(200, json=[release()])
            if request.url.params['page'] == '1':
                return httpx.Response(200, json=[release(f'v1.0.{i}') for i in range(100)])
            return httpx.Response(503)
        cache = self.cache(handler)
        before = cache.get('1.64.0')
        state['refresh'] = True
        self.now += 3601
        self.assertEqual(cache.get('1.64.0'), before)
        self.assertEqual(self.cache(lambda _: httpx.Response(503)).get('1.64.0'), before)

    def test_rate_limit_backoff_avoids_repeated_requests(self):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(429, headers={'Retry-After': '1800'})
        cache = self.cache(handler)
        self.assertEqual(cache.get('1.64.0'), [])
        self.now += 301
        self.assertEqual(cache.get('1.64.0'), [])
        self.assertEqual(len(calls), 1)

    def test_missing_current_release_refreshes_soon_without_announcing_a_draft(self):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(200, json=[release('v1.63.2')] if len(calls) == 1 else [release()])
        cache = self.cache(handler)
        self.assertEqual(cache.get('1.64.0')[0]['version'], '1.63.2')
        self.now += 301
        self.assertEqual(cache.get('1.64.0')[0]['version'], '1.64.0')

    def test_first_outage_is_nonfatal_and_malformed_refresh_does_not_replace_cache(self):
        cache = self.cache(lambda _: httpx.Response(503))
        self.assertEqual(cache.get('1.64.0'), [])
        self.assertFalse(self.path.exists())
        self.path.write_text('{broken cache')
        self.assertEqual(self.cache(lambda _: httpx.Response(200, json={'not': 'a list'})).get('1.64.0'), [])

if __name__ == '__main__':
    unittest.main()
