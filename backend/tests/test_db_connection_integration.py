"""Real pool/transaction and worker-lifecycle acceptance for PR 487.

Uses a disposable SQLite database, or the explicitly provided isolated test URL.
Provider transport is synthetic; no provider credentials or external calls.
"""
import asyncio
import concurrent.futures
import os
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from api import images, recognize, scan_jobs
from database import Base, get_db, release_idle_connection
from models import Card, ImageCache, Setting
from services import scan_queue, scan_candidate_images


class RealConnectionReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        url = os.environ.get('PC487_TEST_DATABASE_URL') or 'sqlite:///' + self.tmp.name + '/test.sqlite'
        kwargs = {'connect_args': {'check_same_thread': False}} if url.startswith('sqlite') else {}
        self.engine = create_engine(url, poolclass=QueuePool, pool_size=1, max_overflow=0,
                                    pool_timeout=.3, **kwargs)
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        with self.Session() as db:
            db.query(ImageCache).delete()
            db.query(Setting).filter(Setting.key.like('pc487%')).delete()
            db.commit()
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmp.cleanup()

    def test_idle_read_returns_the_actual_pool_connection_and_session_is_reusable(self):
        self.db.execute(text('SELECT 1'))
        self.assertEqual(self.engine.pool.checkedout(), 1)
        release_idle_connection(self.db)
        self.assertEqual(self.engine.pool.checkedout(), 0)
        self.assertEqual(self.db.execute(text('SELECT 2')).scalar_one(), 2)

    def test_no_transaction_does_not_open_a_connection(self):
        release_idle_connection(self.db)
        self.assertEqual(self.engine.pool.checkedout(), 0)
        self.assertFalse(self.db.in_transaction())

    def test_unflushed_insert_is_not_persisted_by_release(self):
        self.db.execute(text('SELECT 1'))
        self.db.add(Setting(key='pc487-new', value='unsaved'))
        release_idle_connection(self.db)
        self.assertEqual(self.engine.pool.checkedout(), 1)
        self.db.rollback()
        self.assertIsNone(self.db.get(Setting, 'pc487-new'))

    def test_unflushed_update_is_not_persisted_by_release(self):
        self.db.add(Setting(key='pc487-edit', value='original'))
        self.db.commit()
        row = self.db.get(Setting, 'pc487-edit')
        row.value = 'unsaved'
        release_idle_connection(self.db)
        self.db.rollback()
        self.assertEqual(self.db.get(Setting, 'pc487-edit').value, 'original')

    def test_unflushed_delete_is_not_persisted_by_release(self):
        self.db.add(Setting(key='pc487-delete', value='original'))
        self.db.commit()
        self.db.delete(self.db.get(Setting, 'pc487-delete'))
        release_idle_connection(self.db)
        self.db.rollback()
        self.assertIsNotNone(self.db.get(Setting, 'pc487-delete'))

    def test_documents_that_explicitly_flushed_changes_are_committed(self):
        # A caller precondition, not a promise of general read-only detection.
        self.db.add(Setting(key='pc487-flushed', value='flushed'))
        self.db.flush()
        self.assertFalse(self.db.new or self.db.dirty or self.db.deleted)
        release_idle_connection(self.db)
        self.db.rollback()
        self.assertEqual(self.db.get(Setting, 'pc487-flushed').value, 'flushed')

    def test_real_image_fetch_releases_connection_before_transport_and_persists_cache(self):
        def handler(request):
            self.assertEqual(self.engine.pool.checkedout(), 0)
            with self.Session() as other:
                self.assertEqual(other.execute(text('SELECT 1')).scalar_one(), 1)
            return httpx.Response(200, content=b'synthetic-image', headers={'content-type': 'image/png'})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with patch.object(images, '_client', client):
                result = images._get_or_fetch(self.db, 'pc487-image', 'https://example.invalid/a')
        self.assertEqual(result, (b'synthetic-image', 'image/png'))
        self.assertEqual(self.db.query(ImageCache).filter_by(image_key='pc487-image').one().data,
                         b'synthetic-image')

    def test_image_transport_failure_leaves_pool_available(self):
        def handler(request):
            self.assertEqual(self.engine.pool.checkedout(), 0)
            raise httpx.ReadTimeout('synthetic timeout', request=request)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with patch.object(images, '_client', client):
                with self.assertRaises(Exception) as caught:
                    images._get_or_fetch(self.db, 'pc487-failure', 'https://example.invalid/a')
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(self.engine.pool.checkedout(), 0)
        self.assertEqual(self.db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_candidate_transport_releases_connection_and_persists_real_bytes(self):
        original = httpx.AsyncClient
        async def handler(request):
            self.assertEqual(self.engine.pool.checkedout(), 0)
            with self.Session() as other:
                self.assertEqual(other.execute(text('SELECT 1')).scalar_one(), 1)
            return httpx.Response(200, content=b'synthetic-candidate', headers={'content-type': 'image/png'})
        def factory(**kwargs):
            return original(transport=httpx.MockTransport(handler), **kwargs)
        with patch.object(scan_candidate_images.httpx, 'AsyncClient', side_effect=factory):
            result = asyncio.run(scan_candidate_images.fetch_and_cache_candidate_image(
                self.db, 'https://assets.tcgdex.net/en/test/high.png'))
        self.assertEqual(result, (b'synthetic-candidate', 'image/png'))
        self.assertEqual(self.db.query(ImageCache).filter_by(image_key=scan_candidate_images.cache_key_for(
            'https://assets.tcgdex.net/en/test/high.png')).one().data, b'synthetic-candidate')

    def test_worker_prewarm_persists_cache_before_loop_closes(self):
        original = httpx.AsyncClient
        url = 'https://assets.tcgdex.net/en/pc487/high.png'
        async def handler(request):
            await asyncio.sleep(.02)
            return httpx.Response(200, content=b'worker-artwork', headers={'content-type': 'image/png'})
        def factory(**kwargs):
            return original(transport=httpx.MockTransport(handler), **kwargs)
        async def rank(*args, **kwargs):
            return ([{'id': 'pc487', 'name': 'Synthetic', 'image': url}], 1)
        async def drain(*, max_items):
            await recognize.match_card_info(self.db, {'name': 'Synthetic'}, prewarm_candidates=True)
        with patch('database.SessionLocal', self.Session), \
             patch.object(scan_candidate_images.httpx, 'AsyncClient', side_effect=factory), \
             patch.object(recognize, '_search_and_rank_candidates', side_effect=rank), \
             patch.object(recognize, '_metadata_decision', return_value=(True, 'metadata')):
            scan_jobs._run_drain(drain, 1)
        self.assertEqual(self.engine.pool.checkedout(), 0)
        row = self.db.query(ImageCache).filter_by(image_key=scan_candidate_images.cache_key_for(url)).one()
        self.assertEqual(row.data, b'worker-artwork')

    def test_metadata_fallback_releases_connection_before_transport(self):
        original = httpx.AsyncClient
        observed = []
        async def handler(request):
            observed.append(self.engine.pool.checkedout())
            return httpx.Response(200, json={'hp': 100})
        def factory(**kwargs):
            return original(transport=httpx.MockTransport(handler), **kwargs)
        candidates = [{'id': 'pc487-missing', 'tcg_card_id': 'synthetic-1'}]
        with patch.object(recognize.httpx, 'AsyncClient', side_effect=factory):
            asyncio.run(recognize._fill_candidate_details(self.db, candidates, {'hp': 100}))
        self.assertEqual(observed, [0], 'Metadata download retained a database connection')
        self.assertEqual(candidates[0]['hp'], 100)

    def test_live_search_fallback_releases_connection_before_transport(self):
        observed = []
        async def fallback(*args, **kwargs):
            observed.append(self.engine.pool.checkedout())
            return [], True
        with patch.object(recognize, '_api_search_fallback', side_effect=fallback):
            result = asyncio.run(recognize._search_and_rank_candidates(
                self.db, {'name': 'Pc487SyntheticMissing', 'language': 'en'}))
        self.assertTrue(observed)
        self.assertEqual(set(observed), {0}, 'Live search retained a database connection')
        self.assertEqual(result, ([], 0))

    def test_model_call_holds_no_connection_and_matching_can_query_again(self):
        test = self
        class Provider:
            name = 'synthetic'
            def model(self): return 'synthetic-model'
            def credential(self, db, user_id):
                db.execute(text('SELECT 1'))
                return ''
            def requires_credential(self): return False
            async def generate_text(self, *args):
                test.assertEqual(test.engine.pool.checkedout(), 0)
                with test.Session() as other:
                    test.assertEqual(other.execute(text('SELECT 1')).scalar_one(), 1)
                return '{"name":"Synthetic"}', {}
        async def matching(db, info, **kwargs):
            self.assertEqual(db.execute(text('SELECT 2')).scalar_one(), 2)
            return {'recognized': info}
        with patch.object(recognize, 'resolve_scanner_request_timeout', return_value=30), \
             patch.object(recognize, 'require_scanner_capability_mode', return_value='full'), \
             patch.object(recognize, 'match_card_info', side_effect=matching):
            result = asyncio.run(recognize._recognize_with_provider(
                self.db, 1, b'photo', 'image/jpeg', Provider()))
        self.assertEqual(result['recognized']['name'], 'Synthetic')

    def test_real_pool_exhaustion_does_not_freeze_loop_and_recovers(self):
        self.db.execute(text('SELECT 1'))  # occupy the only connection
        entered = threading.Event()
        def claim():
            entered.set()
            with self.Session() as db:
                db.execute(text('SELECT 1'))
            return None
        async def scenario():
            with patch.object(scan_queue, '_recover_and_claim', side_effect=claim):
                task = asyncio.create_task(scan_queue.drain_scan_queue(max_items=1))
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                # This continuation must run before the waiting checkout times out.
                await asyncio.wait_for(asyncio.sleep(0), .1)
                self.db.rollback()
                return await asyncio.wait_for(task, 2)
        self.assertEqual(asyncio.run(scenario()), 0)
        self.assertEqual(self.engine.pool.checkedout(), 0)

    def test_cache_write_pool_timeout_is_finite_and_session_can_recover(self):
        # Controlled overload, not a reconstruction of the earlier intermittent
        # burst: another transaction owns the only connection after download.
        from sqlalchemy.exc import TimeoutError as PoolTimeout
        acquired = threading.Event()
        release = threading.Event()
        def holder():
            with self.Session() as db:
                db.execute(text('SELECT 1'))
                acquired.set()
                if not release.wait(3):
                    raise AssertionError('Synthetic pool holder exceeded its bound')
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = None
            def handler(request):
                nonlocal future
                self.assertEqual(self.engine.pool.checkedout(), 0)
                future = executor.submit(holder)
                self.assertTrue(acquired.wait(1))
                return httpx.Response(200, content=b'synthetic-overload', headers={'content-type': 'image/png'})
            try:
                with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                    with patch.object(images, '_client', client):
                        with self.assertRaises(PoolTimeout):
                            images._get_or_fetch(self.db, 'pc487-overload', 'https://example.invalid/a')
            finally:
                release.set()
                if future is not None:
                    future.result(timeout=2)
        self.db.rollback()
        self.assertEqual(self.db.execute(text('SELECT 1')).scalar_one(), 1)
        self.db.rollback()
        self.assertEqual(self.engine.pool.checkedout(), 0)

    def test_burst_of_slow_image_fetches_leaves_database_available(self):
        entered = 0
        lock = threading.Lock()
        all_started = threading.Event()
        release = threading.Event()
        def handler(request):
            nonlocal entered
            with lock:
                entered += 1
                if entered == 8:
                    all_started.set()
            if not release.wait(5):
                raise AssertionError('Synthetic download gate timed out')
            return httpx.Response(200, content=b'synthetic-burst', headers={'content-type': 'image/png'})
        import time
        from sqlalchemy import event
        timeline = []
        def record(kind):
            def callback(*args):
                timeline.append((kind, threading.get_ident(), time.monotonic()))
            return callback
        def fetch(index):
            record('fetch-start')()
            try:
                with self.Session() as db:
                    return images._get_or_fetch(db, f'pc487-burst-{index}', 'https://example.invalid/a')
            except Exception as exc:
                record('fetch-error-' + type(exc).__name__)()
                raise
            finally:
                record('fetch-end')()
        for name in ('checkout', 'checkin', 'before_cursor_execute', 'after_cursor_execute', 'commit', 'rollback'):
            event.listen(self.engine, name, record(name))
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with patch.object(images, '_client', client):
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                    futures = [executor.submit(fetch, i) for i in range(8)]
                    try:
                        self.assertTrue(all_started.wait(5), 'A stalled download monopolized the pool')
                        with self.Session() as other:
                            self.assertEqual(other.execute(text('SELECT 1')).scalar_one(), 1)
                    finally:
                        release.set()
                    try:
                        results = [f.result(timeout=5) for f in futures]
                        self.assertTrue(all(result[0] == b'synthetic-burst' for result in results))
                    except Exception:
                        print('POOL_TIMELINE', timeline, flush=True)
                        raise
        self.assertEqual(self.db.query(ImageCache).filter(ImageCache.image_key.like('pc487-burst-%')).count(), 8)
        self.db.rollback()
        if os.environ.get('PC487_POOL_DIAGNOSTIC'):
            held = {}
            durations = []
            for kind, thread, timestamp in timeline:
                if kind == 'checkout':
                    held[thread] = timestamp
                elif kind == 'checkin' and thread in held:
                    durations.append(timestamp - held.pop(thread))
            print('POOL_DIAGNOSTIC', {'max_hold_seconds': max(durations, default=0),
                  'total_hold_seconds': sum(durations), 'unreturned': held,
                  'timeline': timeline}, flush=True)

    def test_cached_image_route_releases_session_before_asgi_body(self):
        with self.Session() as seed:
            existing = seed.get(Card, 'pc487-card_en')
            if existing: seed.delete(existing)
            seed.merge(Setting(key='tcgdex_sync_languages', value='en'))
            seed.add(Card(id='pc487-card_en', name='Synthetic', lang='en',
                          images_small='https://example.invalid/pc487.png'))
            seed.commit()
        app = FastAPI()
        app.include_router(images.router)
        def dependency():
            with self.Session() as db:
                yield db
        app.dependency_overrides[get_db] = dependency
        async def scenario():
            scope = {'type':'http', 'asgi':{'version':'3.0'}, 'method':'GET',
                     'path':'/card/pc487-card_en/small', 'raw_path':b'/card/pc487-card_en/small',
                     'query_string':b'', 'headers':[], 'scheme':'http',
                     'server':('test',80), 'client':('127.0.0.1',1), 'root_path':''}
            messages = []
            async def receive(): return {'type':'http.request', 'body':b'', 'more_body':False}
            async def send(message):
                if message['type'] == 'http.response.body':
                    self.assertEqual(self.engine.pool.checkedout(), 0)
                messages.append(message)
            with patch.object(images, '_get_or_fetch', return_value=(b'synthetic', 'image/png')):
                await app(scope, receive, send)
            self.assertEqual(messages[0]['status'], 200)
            self.assertEqual(messages[-1]['body'], b'synthetic')
        asyncio.run(scenario())


class WorkerLifecycleAcceptanceTests(unittest.TestCase):
    def test_worker_timeout_cancels_and_joins_its_warmup(self):
        closed = threading.Event()
        async def warm():
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()
        async def drain(*, max_items):
            scan_candidate_images.start_candidate_prewarm(warm())
        with patch.object(scan_candidate_images, 'PREWARM_DRAIN_TIMEOUT', .02):
            scan_jobs._run_drain(drain, 1)
        self.assertTrue(closed.is_set())

    def test_failed_warmup_does_not_fail_scan_worker(self):
        async def warm():
            raise ValueError('synthetic warmup failure')
        async def drain(*, max_items):
            scan_candidate_images.start_candidate_prewarm(warm())
        with self.assertLogs(scan_candidate_images.logger, level='WARNING') as logs:
            scan_jobs._run_drain(drain, 1)
        self.assertIn('synthetic warmup failure', '\n'.join(logs.output))

    def test_concurrent_worker_scopes_do_not_cancel_each_others_tasks(self):
        barrier = threading.Barrier(2)
        completed = []
        def run(index):
            async def warm():
                await asyncio.sleep(.01 if index == 0 else .06)
                completed.append(index)
            async def drain(*, max_items):
                scan_candidate_images.start_candidate_prewarm(warm())
                await asyncio.to_thread(barrier.wait, 2)
            scan_jobs._run_drain(drain, 1)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(run, range(2)))
        self.assertEqual(sorted(completed), [0, 1])

    def test_persistent_request_loop_allows_candidate_prewarming_to_finish(self):
        async def scenario():
            completed = asyncio.Event()
            async def warm(candidates):
                await asyncio.sleep(.02)
                completed.set()
            async def rank(*args, **kwargs):
                return ([{'id':'synthetic', 'name':'Synthetic', 'image':'https://assets.tcgdex.net/test.png'}], 1)
            with patch.object(recognize, '_search_and_rank_candidates', side_effect=rank), \
                 patch.object(recognize, '_metadata_decision', return_value=(True, 'metadata')), \
                 patch.object(recognize, 'prewarm_candidate_images', side_effect=warm):
                await recognize.match_card_info(object(), {'name':'Synthetic'}, prewarm_candidates=True)
                await asyncio.wait_for(completed.wait(), .5)
        asyncio.run(scenario())

    def test_queued_worker_does_not_cancel_candidate_prewarming_when_drain_finishes(self):
        completed = threading.Event()
        async def warm(candidates):
            await asyncio.sleep(.02)
            completed.set()
        async def rank(*args, **kwargs):
            return ([{'id':'synthetic', 'name':'Synthetic', 'image':'https://assets.tcgdex.net/test.png'}], 1)
        async def drain(*, max_items):
            await recognize.match_card_info(object(), {'name':'Synthetic'}, prewarm_candidates=True)
            return 1
        with patch.object(recognize, '_search_and_rank_candidates', side_effect=rank), \
             patch.object(recognize, '_metadata_decision', return_value=(True, 'metadata')), \
             patch.object(recognize, 'prewarm_candidate_images', side_effect=warm):
            scan_jobs._run_drain(drain, 1)
        self.assertTrue(completed.is_set(), 'Finishing the scan cancelled its candidate-image warm-up')

    def test_processing_limit_is_shared_across_worker_event_loops(self):
        lock = threading.Lock()
        state = {'active':0, 'peak':0}
        barrier = threading.Barrier(6)
        def run():
            barrier.wait(timeout=5)
            async def work():
                async with scan_queue._scan_processing_semaphore:
                    with lock:
                        state['active'] += 1
                        state['peak'] = max(state['peak'], state['active'])
                    try:
                        await asyncio.sleep(.03)
                    finally:
                        with lock: state['active'] -= 1
            asyncio.run(work())
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
            list(executor.map(lambda _: run(), range(6)))
        self.assertEqual(state['active'], 0)
        self.assertEqual(state['peak'], scan_queue.MAX_CONCURRENT_SCAN_PROCESSING)


if __name__ == '__main__':
    unittest.main()
