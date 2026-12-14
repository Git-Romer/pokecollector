"""The app-wide SlowAPI default limit must reach routes on included routers."""

import unittest

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware, _should_exempt
from slowapi.util import get_remote_address

import main
from api import public
from services.rate_limit_middleware import RouterAwareSlowAPIMiddleware, find_route_handler


def build_app(default_limit="2/minute"):
    limiter = Limiter(key_func=get_remote_address, default_limits=[default_limit])
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(RouterAwareSlowAPIMiddleware)

    @app.get("/on-app")
    def on_app():
        return {}

    router = APIRouter()
    nested = APIRouter()

    @router.get("/limited")
    def limited():
        return {}

    @router.get("/exempt")
    @limiter.exempt
    def exempt():
        return {}

    # Declared after /exempt, and also matches it: routing picks /exempt, so
    # the exemption must follow it rather than this catch-all.
    @router.get("/{item_id}")
    def item(item_id: str):
        return {}

    @nested.post("/deep")
    def deep():
        return {}

    router.include_router(nested, prefix="/nested")
    app.include_router(router, prefix="/api/things")

    # Declared on the app after the include, so it comes later in app.routes:
    # routing dispatches /api/things/exempt to the router's exempt handler, and
    # the limiter must follow routing rather than take this last full match.
    @app.get("/api/things/exempt")
    def shadowed_exempt():
        return {}

    images = APIRouter()

    @images.get("/card/{card_id}/small")
    def card_thumbnail(card_id: str):
        return {}

    app.include_router(images, prefix="/api/images")

    return app


def build_cors_app():
    """Mirror main.py: the rate limiter sits inside CORSMiddleware."""
    limiter = Limiter(key_func=get_remote_address, default_limits=["2/minute"])
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(RouterAwareSlowAPIMiddleware)

    router = APIRouter()

    @router.get("/limited")
    def limited():
        return {}

    app.include_router(router, prefix="/api")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["https://app.example"],
        allow_credentials=True,
        allow_methods=["GET"],
        allow_headers=["Authorization"],
    )
    return app


def status_codes(client, method, path, count=3):
    return [client.request(method, path).status_code for _ in range(count)]


class DefaultLimitReachesIncludedRoutersTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(build_app())
        self.addCleanup(self.client.close)

    def test_included_router_route_is_limited_past_the_default(self):
        self.assertEqual(status_codes(self.client, "GET", "/api/things/limited"), [200, 200, 429])

    def test_route_on_a_nested_included_router_is_limited(self):
        self.assertEqual(status_codes(self.client, "POST", "/api/things/nested/deep"), [200, 200, 429])

    def test_route_declared_on_the_app_is_still_limited(self):
        self.assertEqual(status_codes(self.client, "GET", "/on-app"), [200, 200, 429])

    def test_exempt_route_on_an_included_router_is_not_limited(self):
        self.assertEqual(status_codes(self.client, "GET", "/api/things/exempt", count=5), [200] * 5)

    def test_exemption_follows_the_route_routing_dispatches(self):
        # The app-declared /api/things/exempt returns a non-exempt handler, but
        # it is never dispatched: the earlier include wins. Taking the last
        # full match, as stock slowapi does, would limit a route that does not run.
        self.assertEqual(status_codes(self.client, "GET", "/api/things/exempt", count=5), [200] * 5)

    def test_unrouted_requests_are_not_counted(self):
        self.assertEqual(status_codes(self.client, "GET", "/nowhere"), [404, 404, 404])
        self.assertEqual(status_codes(self.client, "GET", "/api/things/nested/deep"), [405, 405, 405])


class CorsOnRejectionTests(unittest.TestCase):
    def test_a_rate_limited_response_keeps_the_cors_headers(self):
        client = TestClient(build_cors_app())
        self.addCleanup(client.close)
        responses = [
            client.get("/api/limited", headers={"Origin": "https://app.example"})
            for _ in range(3)
        ]
        self.assertEqual([response.status_code for response in responses], [200, 200, 429])
        # The limiter must stay inside CORSMiddleware, or browsers see an opaque
        # network error instead of the 429 the SPA can explain.
        self.assertEqual(
            responses[-1].headers.get("access-control-allow-origin"),
            "https://app.example",
        )


class RestoredLimitKeyTests(unittest.TestCase):
    """What the restored default limit actually buckets.

    slowapi keys a default limit by the client address and the exact request
    path. Behind a reverse proxy every browser has the proxy's address, so an
    instance shares each path's bucket; 60 distinct card thumbnails are 60
    buckets and must not be refused.
    """

    def client(self, address="198.51.100.5", app=None):
        client = TestClient(app or build_app(), client=(address, 50000))
        self.addCleanup(client.close)
        return client

    def test_a_path_is_limited_from_the_sixty_first_request(self):
        client = self.client(app=build_app("60/minute"))
        self.assertEqual(
            status_codes(client, "GET", "/api/things/limited", count=61),
            [200] * 60 + [429],
        )

    def test_distinct_image_paths_do_not_share_one_bucket(self):
        client = self.client(app=build_app("60/minute"))
        codes = [
            client.get(f"/api/images/card/card-{index}/small").status_code
            for index in range(61)
        ]
        self.assertEqual(codes, [200] * 61)

    def test_the_same_image_path_is_still_limited(self):
        self.assertEqual(
            status_codes(self.client(), "GET", "/api/images/card/card-0/small"),
            [200, 200, 429],
        )

    def test_a_different_client_address_gets_its_own_bucket(self):
        app = build_app()
        first = self.client("203.0.113.10", app)
        second = self.client("203.0.113.11", app)
        self.assertEqual(status_codes(first, "GET", "/api/things/limited"), [200, 200, 429])
        self.assertEqual(status_codes(second, "GET", "/api/things/limited"), [200, 200, 429])

    def test_polling_devices_share_the_real_sixty_request_budget(self):
        app = build_app("60/minute")
        clients = [self.client("198.51.100.5", app) for _ in range(3)]
        # Twenty polls per device represent the existing three-second polling
        # interval for one minute. Initial fetches/retries need extra headroom.
        codes = [
            client.get("/api/things/limited").status_code
            for _ in range(20)
            for client in clients
        ]
        self.assertEqual(codes, [200] * 60)
        self.assertEqual(clients[0].get("/api/things/limited").status_code, 429)

    def test_forwarded_header_alone_does_not_change_the_client_bucket(self):
        client = self.client()
        codes = [
            client.get(
                "/api/things/limited",
                headers={"X-Forwarded-For": address},
            ).status_code
            for address in ("203.0.113.1", "203.0.113.2", "203.0.113.3")
        ]
        self.assertEqual(codes, [200, 200, 429])

    def test_clients_behind_one_address_share_the_bucket(self):
        # The stock compose gives every browser one address: nginx's.
        app = build_app()
        first = self.client("198.51.100.5", app)
        second = self.client("198.51.100.5", app)
        self.assertEqual(status_codes(first, "GET", "/api/things/limited"), [200, 200, 429])
        self.assertEqual(second.get("/api/things/limited").status_code, 429)


class ApplicationWiringTests(unittest.TestCase):
    def test_app_wires_the_router_aware_middleware_instead_of_the_stock_one(self):
        classes = [entry.cls for entry in main.app.user_middleware]
        self.assertIn(RouterAwareSlowAPIMiddleware, classes)
        # Both wired would check every request twice and count it twice.
        self.assertNotIn(SlowAPIMiddleware, classes)

    def test_real_included_router_routes_resolve_to_their_handlers(self):
        scope = {"type": "http", "method": "GET", "path": "/api/public/profiles/someone"}
        self.assertIs(find_route_handler(main.app.routes, scope), public.get_public_profile)

    def test_a_real_public_route_is_not_treated_as_exempt(self):
        scope = {"type": "http", "method": "GET", "path": "/api/public/profiles/someone"}
        handler = find_route_handler(main.app.routes, scope)
        self.assertIsNotNone(handler)
        self.assertFalse(_should_exempt(main.app.state.limiter, handler))


if __name__ == "__main__":
    unittest.main()
