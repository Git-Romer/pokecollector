"""Queued manual work and scheduled work share one artwork-run owner."""
import unittest
from models import User
from unittest.mock import patch

from fastapi import BackgroundTasks
from api.sync import trigger_artwork_recheck
from services import artwork_backfill as artwork


class ArtworkRunLifecycleTests(unittest.TestCase):
    def test_reserved_run_can_only_be_claimed_once(self):
        import threading
        from unittest.mock import Mock
        entered, finish = threading.Event(), threading.Event()
        calls = []
        errors = []
        run_id = artwork.reserve_artwork_sweep()

        def candidates(*args, **kwargs):
            calls.append(threading.get_ident())
            if len(calls) == 1:
                entered.set()
                if not finish.wait(5):
                    raise RuntimeError("test worker timed out")
            return []

        def worker():
            try:
                artwork.run_artwork_sweep(Mock(), limit=1, _run_id=run_id)
            except Exception as exc:
                errors.append(exc)

        with patch.object(artwork, "_candidate_sets", side_effect=candidates), patch.object(artwork, "_record_sweep_finished"):
            thread = threading.Thread(target=worker)
            thread.start()
            try:
                self.assertTrue(entered.wait(5))
                duplicate = artwork.run_artwork_sweep(Mock(), limit=1, _run_id=run_id)
                self.assertFalse(duplicate.get("started", True))
                self.assertEqual(len(calls), 1)
                self.assertTrue(artwork.is_sweep_running())
            finally:
                finish.set()
                thread.join(5)
                artwork._release_artwork_sweep(run_id)
            self.assertFalse(thread.is_alive())
        self.assertFalse(errors)
        self.assertFalse(artwork.is_sweep_running())


    def test_invalid_manual_set_ids_fail_before_queueing(self):
        from fastapi import HTTPException
        for value in ("sv1_en", {"sv1_en": True}, True, [1], [""], ["x" * 201], ["x"] * 41):
            with self.subTest(value=value):
                tasks = BackgroundTasks()
                try:
                    with self.assertRaises(HTTPException) as caught:
                        trigger_artwork_recheck(tasks, {"setIds": value}, None, User(id="admin", role="admin"))
                    self.assertEqual(caught.exception.status_code, 422)
                    self.assertFalse(tasks.tasks)
                finally:
                    if artwork.is_sweep_running():
                        artwork._release_artwork_sweep(artwork._active_run_id)


    def test_invalid_manual_limits_fail_before_queueing(self):
        from fastapi import HTTPException
        for limit in (0, -1, 41, True, "2", 1.5):
            with self.subTest(limit=limit):
                tasks = BackgroundTasks()
                try:
                    with self.assertRaises(HTTPException) as caught:
                        trigger_artwork_recheck(tasks, {"limit": limit}, None, User(id="admin", role="admin"))
                    self.assertEqual(caught.exception.status_code, 422)
                    self.assertFalse(tasks.tasks)
                finally:
                    if artwork.is_sweep_running():
                        artwork._release_artwork_sweep(artwork._active_run_id)
        self.assertFalse(artwork.is_sweep_running())

    def test_second_manual_request_cannot_queue_before_first_worker_starts(self):
        tasks = BackgroundTasks()
        first = trigger_artwork_recheck(tasks, {}, None, User(id="admin", role="admin"))
        try:
            second = trigger_artwork_recheck(tasks, {}, None, User(id="admin", role="admin"))
            self.assertTrue(first["started"])
            self.assertFalse(second["started"])
            self.assertEqual(len(tasks.tasks), 1)
            self.assertTrue(artwork.is_sweep_running())
        finally:
            # Execute only a synthetic empty run, never a provider request.
            with patch.object(artwork, "_candidate_sets", return_value=[]), patch.object(artwork, "_record_sweep_finished"), patch.object(artwork, "_batch_size", return_value=40):
                for task in tasks.tasks:
                    task.func(*task.args, **task.kwargs)
        self.assertFalse(artwork.is_sweep_running())
