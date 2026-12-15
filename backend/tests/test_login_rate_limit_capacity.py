"""Capacity, recovery and contention contracts for password login budgets."""
import concurrent.futures
import unittest
from services.login_rate_limit import LoginRateLimiter


class LoginCapacityTests(unittest.TestCase):
    def test_inserting_two_keys_never_exceeds_capacity(self):
        limiter = LoginRateLimiter(max_keys=3)
        self.assertTrue(limiter.check("client-a", "alice").allowed)
        self.assertFalse(limiter.check("client-b", "bob").allowed)
        self.assertLessEqual(len(limiter._windows), 3)

    def test_live_existing_identity_can_use_remaining_budget_when_full(self):
        limiter = LoginRateLimiter(max_keys=2)
        self.assertTrue(limiter.check("client-a", "alice").allowed)
        self.assertTrue(limiter.check("client-a", "alice").allowed)
        self.assertFalse(limiter.check("client-b", "bob").allowed)

    def test_capacity_denial_does_not_create_partial_keys(self):
        limiter = LoginRateLimiter(max_keys=3)
        limiter.check("client-a", "alice")
        before = {key: list(value) for key, value in limiter._windows.items()}
        limiter.check("client-b", "bob")
        self.assertEqual(limiter._windows, before)

    def test_expired_entries_beyond_first_prune_batch_are_reclaimed(self):
        now = [0.0]
        limiter = LoginRateLimiter(max_keys=140, clock=lambda: now[0])
        # Put live entries at the front, then expired entries at the back.
        for index in range(35):
            limiter.check(f"live-{index}", "alice")
        for index in range(35):
            limiter.check(f"old-{index}", "alice")
        now[0] = 50.0
        for index in range(35):
            limiter.check(f"live-{index}", "alice")
        now[0] = 60.0
        self.assertTrue(limiter.check("new-client", "alice").allowed)
        self.assertLessEqual(len(limiter._windows), 140)

    def test_exact_window_boundary_expires(self):
        now = [0.0]
        limiter = LoginRateLimiter(clock=lambda: now[0])
        for _ in range(5):
            self.assertTrue(limiter.check("client", "alice").allowed)
        now[0] = 59.0
        self.assertEqual(limiter.check("client", "alice").retry_after, 1)
        now[0] = 60.0
        self.assertTrue(limiter.check("client", "alice").allowed)

    def test_concurrent_requests_cannot_overrun_identity_limit(self):
        limiter = LoginRateLimiter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            allowed = list(pool.map(lambda _: limiter.check("client", "alice").allowed, range(40)))
        self.assertEqual(sum(allowed), 5)

    def test_concurrent_new_clients_cannot_overrun_store(self):
        limiter = LoginRateLimiter(max_keys=7)
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            list(pool.map(lambda index: limiter.check(f"client-{index}", "alice"), range(30)))
        self.assertLessEqual(len(limiter._windows), 7)
