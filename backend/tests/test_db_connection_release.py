"""Slow work must not hold pooled database connections or block the event loop.

A request that keeps its session's connection idle in a transaction while it
waits on an image fetch, a model call or a slow client ties up one of the
pool's connections for that whole time. Enough of them at once empty the pool,
and the scan queue's background drain then waited for a connection on the
event loop itself, so nothing could finish and hand one back.
"""

import asyncio
import threading
import types
import unittest
from unittest.mock import patch

try:
    from fastapi.routing import APIRoute

    from api import images, scan_jobs
    from database import release_idle_connection
    from models import ScanJob
    from services import scan_queue, scan_storage

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


class _TxSession:
    """Just enough of a Session to see when a transaction ends."""

    def __init__(self, pending=False):
        self.events = []
        self.new = {"row"} if pending else set()
        self.dirty = set()
        self.deleted = set()

    def in_transaction(self):
        return True

    def commit(self):
        self.events.append("commit")


@unittest.skipUnless(DEPS_AVAILABLE, "backend dependencies not installed")
class ReleaseIdleConnectionTests(unittest.TestCase):
    def test_ends_a_read_only_transaction(self):
        session = _TxSession()
        release_idle_connection(session)
        self.assertEqual(session.events, ["commit"])

    def test_never_commits_pending_changes(self):
        session = _TxSession(pending=True)
        release_idle_connection(session)
        self.assertEqual(session.events, [])

    def test_ignores_stand_ins_without_transactions(self):
        release_idle_connection(object())

    def test_a_card_image_fetch_holds_no_connection(self):
        session = _TxSession()
        session.query = lambda *_a: types.SimpleNamespace(
            filter=lambda *_b: types.SimpleNamespace(first=lambda: None)
        )
        session.add = lambda _entry: session.events.append("add")

        class Client:
            def get(self, url):
                session.events.append("fetch")
                return types.SimpleNamespace(raise_for_status=lambda: None, headers={}, content=b"img")

        with patch.object(images, "_client", Client()):
            images._get_or_fetch(session, "key", "https://example.invalid/a.png")
        self.assertEqual(session.events[:2], ["commit", "fetch"])


class _UploadSession:
    def __init__(self):
        self.added = []

    def add(self, row):
        if isinstance(row, ScanJob):
            row.id = 1
        self.added.append(row)

    def flush(self):
        pass

    def execute(self, *_args, **_kwargs):
        pass

    def commit(self):
        pass

    def refresh(self, _row):
        pass

    def rollback(self):
        pass


@unittest.skipUnless(DEPS_AVAILABLE, "backend dependencies not installed")
class UploadWorkOffTheLoopTests(unittest.TestCase):
    def test_each_photo_is_processed_on_a_worker_thread(self):
        threads = {}
        sanitized = types.SimpleNamespace(content_type="image/jpeg")

        def note(name, value):
            def run(*_args, **_kwargs):
                threads[name] = threading.get_ident()
                return value
            return run

        async def read(_upload, **_kwargs):
            return b"raw"

        async def scenario():
            loop_thread = threading.get_ident()
            session = _UploadSession()
            with patch.object(scan_storage, "read_limited_upload", side_effect=read), \
                    patch.object(scan_storage, "sanitize_image_bytes", side_effect=note("sanitize", sanitized)), \
                    patch.object(scan_storage, "store_sanitized_image", side_effect=note("store", ("1/abc.jpg", 3))):
                await scan_storage.create_scan_job(session, 5, ["upload"])
            return loop_thread, session

        loop_thread, session = asyncio.run(scenario())
        self.assertEqual(len(session.added), 2)  # the job and its one item
        self.assertEqual(set(threads), {"sanitize", "store"})
        self.assertNotIn(loop_thread, threads.values())


@unittest.skipUnless(DEPS_AVAILABLE, "backend dependencies not installed")
class RequestDrainWorkerTests(unittest.TestCase):
    """A scan's recognition runs off the request loop, on its own loop."""

    def test_a_kick_drains_on_another_thread_and_loop(self):
        seen = {}
        done = threading.Event()

        async def drain(*, max_items):
            seen["thread"] = threading.get_ident()
            seen["loop"] = asyncio.get_running_loop()
            seen["max_items"] = max_items
            done.set()
            return 0

        async def request():
            with patch.object(scan_jobs, "drain_scan_queue", new=drain):
                scan_jobs._kick_drain(max_items=2)
                self.assertTrue(await asyncio.to_thread(done.wait, 5))
            return threading.get_ident(), asyncio.get_running_loop()

        request_thread, request_loop = asyncio.run(request())
        self.assertEqual(seen["max_items"], 2)
        self.assertNotEqual(seen["thread"], request_thread)
        self.assertIsNot(seen["loop"], request_loop)

    def test_a_failing_drain_is_logged_not_raised(self):
        async def drain(*, max_items):
            raise RuntimeError("boom")

        with self.assertLogs(scan_jobs.logger, level="ERROR"):
            scan_jobs._run_drain(drain, 1)


@unittest.skipUnless(DEPS_AVAILABLE, "backend dependencies not installed")
class ImageRouteSessionScopeTests(unittest.TestCase):
    def test_image_sessions_close_before_the_bytes_are_sent(self):
        routes = [r for r in images.router.routes if isinstance(r, APIRoute)]
        self.assertTrue(routes)
        for route in routes:
            with self.subTest(path=route.path):
                db_deps = [d for d in route.dependant.dependencies if d.call is images.get_db]
                self.assertTrue(db_deps)
                self.assertTrue(all(d.scope == "function" for d in db_deps))


@unittest.skipUnless(DEPS_AVAILABLE, "backend dependencies not installed")
class DrainOffTheLoopTests(unittest.TestCase):
    def test_claiming_runs_on_a_worker_thread(self):
        seen = []

        def claim():
            seen.append(threading.get_ident())
            return None

        async def drain():
            loop_thread = threading.get_ident()
            with patch.object(scan_queue, "_recover_and_claim", side_effect=claim):
                processed = await scan_queue.drain_scan_queue(max_items=3)
            return loop_thread, processed

        loop_thread, processed = asyncio.run(drain())

        self.assertEqual(processed, 0)
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0], loop_thread)

    def test_a_slow_claim_does_not_freeze_other_requests(self):
        release = threading.Event()

        def claim():
            release.wait(timeout=5)
            return None

        async def scenario():
            with patch.object(scan_queue, "_recover_and_claim", side_effect=claim):
                drain = asyncio.create_task(scan_queue.drain_scan_queue(max_items=1))
                await asyncio.sleep(0.05)
                # The loop still serves other work while the claim waits.
                ticked = await asyncio.wait_for(asyncio.sleep(0, result=True), timeout=1)
                release.set()
                await drain
            return ticked

        self.assertTrue(asyncio.run(scenario()))


if __name__ == "__main__":
    unittest.main()
