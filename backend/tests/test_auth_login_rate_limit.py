"""Password-login throttling is scoped to the real client and username."""

import unittest
from unittest.mock import patch

try:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    import main
    from database import Base, get_db
    from models import User
    from services.login_rate_limit import (
        LOGIN_ATTEMPTS_PER_CLIENT,
        LOGIN_ATTEMPTS_PER_USERNAME,
        LoginRateLimiter,
        normalize_client_address,
        normalize_username,
        password_login_limiter,
    )

    TEST_DEPENDENCIES_AVAILABLE = True
except ModuleNotFoundError:
    TEST_DEPENDENCIES_AVAILABLE = False


PROXY_ADDRESS = "172.16.238.250"
CLIENT_A = "198.51.100.10"
CLIENT_B = "198.51.100.11"


@unittest.skipUnless(
    TEST_DEPENDENCIES_AVAILABLE,
    "Backend dependencies are not installed in this lightweight test environment",
)
class PasswordLoginRateLimitRouteTests(unittest.TestCase):
    def setUp(self):
        password_login_limiter.reset()
        self.addCleanup(password_login_limiter.reset)
        # The restored global middleware also counts these real login calls.
        # Isolate its real storage, rather than disabling enforcement.
        main.app.state.limiter._storage.reset()
        self.addCleanup(main.app.state.limiter._storage.reset)

        auth_mode = patch.dict("os.environ", {"AUTH_MODE": "local"})
        auth_mode.start()
        self.addCleanup(auth_mode.stop)

        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine, tables=[User.__table__])
        Session = sessionmaker(bind=engine)
        self.addCleanup(engine.dispose)

        def override_get_db():
            db = Session()
            try:
                yield db
            finally:
                db.close()

        main.app.dependency_overrides[get_db] = override_get_db
        self.addCleanup(main.app.dependency_overrides.pop, get_db, None)

    def proxied_client(self, *, peer=PROXY_ADDRESS):
        """A test client whose immediate peer is the trusted frontend proxy."""
        app = ProxyHeadersMiddleware(main.app, trusted_hosts=PROXY_ADDRESS)
        client = TestClient(app, client=(peer, 50000))
        self.addCleanup(client.close)
        return client

    def login(self, client, username, forwarded_for=None):
        headers = {}
        if forwarded_for is not None:
            headers["X-Forwarded-For"] = forwarded_for
        return client.post(
            "/api/auth/login",
            data={"username": username, "password": "synthetic-wrong-password"},
            headers=headers,
        )

    def test_two_proxied_clients_get_separate_username_buckets(self):
        first = self.proxied_client()
        second = self.proxied_client()

        for _ in range(LOGIN_ATTEMPTS_PER_USERNAME):
            self.assertEqual(self.login(first, "alice", CLIENT_A).status_code, 401)

        blocked = self.login(first, "alice", CLIENT_A)
        self.assertEqual(blocked.status_code, 429)
        self.assertGreaterEqual(int(blocked.headers["retry-after"]), 1)
        self.assertEqual(blocked.headers.get("cache-control"), "no-store")

        # The same username from another forwarded client is a different bucket.
        self.assertEqual(self.login(second, "alice", CLIENT_B).status_code, 401)

    def test_forwarded_header_from_untrusted_peer_is_ignored(self):
        # The app is not behind the proxy middleware here, so the immediate
        # peer is untrusted and every forwarded value must be ignored.
        direct = TestClient(main.app, client=("203.0.113.7", 50000))
        self.addCleanup(direct.close)

        for index in range(LOGIN_ATTEMPTS_PER_USERNAME):
            response = self.login(direct, "alice", f"198.51.100.{index + 1}")
            self.assertEqual(response.status_code, 401)

        # If the spoofed header were trusted, each attempt would have its own
        # client bucket and this one would still be accepted.
        self.assertEqual(self.login(direct, "alice", "198.51.100.99").status_code, 429)

    def test_trusted_proxy_uses_the_rightmost_untrusted_hop(self):
        client = self.proxied_client()

        for _ in range(LOGIN_ATTEMPTS_PER_USERNAME):
            response = self.login(
                client, "alice", f"{CLIENT_A}, {PROXY_ADDRESS}"
            )
            self.assertEqual(response.status_code, 401)
        self.assertEqual(
            self.login(client, "alice", f"{CLIENT_A}, {PROXY_ADDRESS}").status_code,
            429,
        )

    def test_one_username_lockout_does_not_block_another(self):
        client = self.proxied_client()

        for _ in range(LOGIN_ATTEMPTS_PER_USERNAME):
            self.assertEqual(self.login(client, "alice", CLIENT_A).status_code, 401)
        self.assertEqual(self.login(client, "alice", CLIENT_A).status_code, 429)

        self.assertEqual(self.login(client, "bob", CLIENT_A).status_code, 401)

    def test_one_client_cannot_spray_many_usernames(self):
        client = self.proxied_client()

        for index in range(LOGIN_ATTEMPTS_PER_CLIENT):
            response = self.login(client, f"synthetic-user-{index}", CLIENT_A)
            self.assertEqual(response.status_code, 401)

        blocked = self.login(client, "synthetic-user-final", CLIENT_A)
        self.assertEqual(blocked.status_code, 429)

        # The cap belongs to that client address, not to the instance.
        other = self.proxied_client()
        self.assertEqual(self.login(other, "alice", CLIENT_B).status_code, 401)


@unittest.skipUnless(
    TEST_DEPENDENCIES_AVAILABLE,
    "Backend dependencies are not installed in this lightweight test environment",
)
class LoginRateLimiterTests(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.limiter = LoginRateLimiter(clock=lambda: self.now[0])

    def test_case_and_whitespace_variants_share_one_budget(self):
        for variant in ("Alice", " alice ", "ALICE", "alice"):
            self.assertTrue(self.limiter.check(CLIENT_A, variant).allowed)
        # A different normalised name keeps its own budget.
        self.assertTrue(self.limiter.check(CLIENT_A, "alicé").allowed)
        self.assertTrue(self.limiter.check(CLIENT_A, "  ALICE  ").allowed)
        self.assertFalse(self.limiter.check(CLIENT_A, "Alice").allowed)

    def test_window_expiry_frees_the_budget(self):
        for _ in range(LOGIN_ATTEMPTS_PER_USERNAME):
            self.assertTrue(self.limiter.check(CLIENT_A, "alice").allowed)

        blocked = self.limiter.check(CLIENT_A, "alice")
        self.assertFalse(blocked.allowed)
        self.assertGreaterEqual(blocked.retry_after, 1)
        self.assertLessEqual(blocked.retry_after, 60)

        self.now[0] += 61
        self.assertTrue(self.limiter.check(CLIENT_A, "alice").allowed)

    def test_client_cap_is_independent_of_username(self):
        for index in range(LOGIN_ATTEMPTS_PER_CLIENT):
            self.assertTrue(self.limiter.check(CLIENT_A, f"user-{index}").allowed)
        self.assertFalse(self.limiter.check(CLIENT_A, "another").allowed)
        self.assertTrue(self.limiter.check(CLIENT_B, "another").allowed)

    def test_bounded_store_fails_closed_then_reclaims_expired_keys(self):
        small = LoginRateLimiter(max_keys=4, clock=lambda: self.now[0])
        self.assertTrue(small.check(CLIENT_A, "alice").allowed)
        self.assertTrue(small.check(CLIENT_B, "bob").allowed)

        blocked = small.check("198.51.100.12", "carol")
        self.assertFalse(blocked.allowed)
        self.assertEqual(blocked.retry_after, 60)

        self.now[0] += 61
        self.assertTrue(small.check("198.51.100.12", "carol").allowed)

    def test_address_and_username_normalisation(self):
        self.assertEqual(normalize_client_address("2001:DB8::1"), "2001:db8::1")
        self.assertEqual(normalize_client_address(None), "unknown")
        self.assertEqual(normalize_username("  ＰＩＫＡ  "), "pika")
