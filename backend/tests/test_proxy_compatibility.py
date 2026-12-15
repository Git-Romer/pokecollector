"""Proxy-chain compatibility under the repository-pinned Uvicorn runtime."""
import unittest
from fastapi import APIRouter, FastAPI, Request
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
from tests import test_auth_login_rate_limit as login_tests
from tests.test_rate_limit_middleware import build_app

FRONT = "172.16.238.250"
EDGE = "192.0.2.10"


class ProxyAddressMatrixTests(unittest.TestCase):
    def probe(self, peer, forwarded=None, trusted=FRONT, proto=None):
        app = FastAPI()
        @app.get("/probe")
        def identity(request: Request):
            return {"client": request.client.host, "scheme": request.scope["scheme"]}
        with TestClient(ProxyHeadersMiddleware(app, trusted_hosts=trusted), client=(peer, 12345)) as client:
            headers = {}
            if forwarded is not None:
                headers["X-Forwarded-For"] = forwarded
            if proto is not None:
                headers["X-Forwarded-Proto"] = proto
            return client.get("/probe", headers=headers).json()

    def test_direct_lan_client_ignores_forged_headers(self):
        self.assertEqual(self.probe("10.5.1.40", "198.51.100.1", proto="https"), {"client": "10.5.1.40", "scheme": "http"})

    def test_bundled_proxy_uses_actual_rightmost_client_not_forged_prefix(self):
        self.assertEqual(self.probe(FRONT, "203.0.113.99, 10.5.1.40")["client"], "10.5.1.40")

    def test_external_proxy_without_trust_safely_shares_edge_address(self):
        self.assertEqual(self.probe(FRONT, "198.51.100.1, " + EDGE)["client"], EDGE)

    def test_external_proxy_with_explicit_trust_recovers_client_and_tls(self):
        self.assertEqual(self.probe(FRONT, "198.51.100.1, " + EDGE, FRONT + "," + EDGE, "https"), {"client": "198.51.100.1", "scheme": "https"})

    def test_multiple_trusted_hops_skip_only_the_configured_hops(self):
        trust = FRONT + "," + EDGE + ",192.0.2.11"
        self.assertEqual(self.probe(FRONT, "203.0.113.9, 198.51.100.1, " + EDGE + ", 192.0.2.11", trust)["client"], "198.51.100.1")

    def test_ipv6_client_survives_ipv4_proxy_chain(self):
        self.assertEqual(self.probe(FRONT, "2001:db8::40, " + EDGE, FRONT + "," + EDGE)["client"], "2001:db8::40")

    def test_ipv6_immediate_proxy_can_be_trusted_explicitly(self):
        self.assertEqual(self.probe("2001:db8::250", "2001:db8::40", "2001:db8::250")["client"], "2001:db8::40")

    def test_missing_header_uses_immediate_peer(self):
        self.assertEqual(self.probe(FRONT)["client"], FRONT)

    def test_custom_frontend_address_and_proxy_trust(self):
        self.assertEqual(self.probe("10.77.42.250", "10.5.1.40", "10.77.42.250")["client"], "10.5.1.40")

    def test_default_trust_does_not_follow_changed_frontend_implicitly(self):
        self.assertEqual(self.probe("10.77.42.250", "10.5.1.40")["client"], "10.77.42.250")

    def test_general_api_limit_separates_trusted_forwarded_clients(self):
        app = ProxyHeadersMiddleware(build_app(), trusted_hosts=FRONT)
        with TestClient(app, client=(FRONT, 12345)) as client:
            first = [client.get("/api/things/limited", headers={"X-Forwarded-For": "198.51.100.1"}).status_code for _ in range(3)]
            other = client.get("/api/things/limited", headers={"X-Forwarded-For": "198.51.100.2"}).status_code
        self.assertEqual(first, [200, 200, 429])
        self.assertEqual(other, 200)

    def test_same_nat_address_remains_a_shared_api_budget(self):
        app = ProxyHeadersMiddleware(build_app(), trusted_hosts=FRONT)
        with TestClient(app, client=(FRONT, 12345)) as client:
            codes = [client.get("/api/things/limited", headers={"X-Forwarded-For": "198.51.100.9"}).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])


class LoginCompatibilityTests(login_tests.PasswordLoginRateLimitRouteTests):
    def test_valid_existing_user_gets_usable_session_and_success_counts(self):
        from database import get_db
        from models import User
        from services.auth import hash_password
        import main
        db_gen = main.app.dependency_overrides[get_db]()
        db = next(db_gen)
        try:
            db.add(User(username="existing-user", hashed_password=hash_password("synthetic-password"), is_active=True, role="admin"))
            db.commit()
            client = self.proxied_client()
            response = client.post("/api/auth/login", data={"username": "existing-user", "password": "synthetic-password"}, headers={"X-Forwarded-For": "198.51.100.101"})
            self.assertEqual(response.status_code, 200)
            token = response.json()["access_token"]
            me = client.get("/api/auth/me", headers={"Authorization": "Bearer " + token, "X-Forwarded-For": "198.51.100.101"})
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.json()["username"], "existing-user")
            for _ in range(4):
                self.assertEqual(self.login(client, "existing-user", "198.51.100.101").status_code, 401)
            self.assertEqual(self.login(client, "existing-user", "198.51.100.101").status_code, 429)
        finally:
            db_gen.close()

    def test_shared_nat_allows_different_usernames_until_client_cap(self):
        client = self.proxied_client()
        for name in ("alice", "bob", "carol", "dave"):
            for _ in range(5):
                self.assertEqual(self.login(client, name, "198.51.100.201").status_code, 401)
        self.assertEqual(self.login(client, "erin", "198.51.100.201").status_code, 429)
