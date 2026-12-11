"""CORS policy tests for the wildcard and explicit-origin modes.

A wildcard allowlist cannot be combined with credentialed CORS: browsers
reject ``Access-Control-Allow-Origin: *`` on a request that carries
credentials, so the wildcard mode must not advertise
``Access-Control-Allow-Credentials``. These tests drive real preflight and
simple requests through ``CORSMiddleware`` built by the same helper the app
uses, instead of asserting on middleware keyword arguments alone.
"""
import os
import unittest

os.environ.setdefault("JWT_SECRET_KEY", "focused-cors-config-test-secret")

try:
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.testclient import TestClient

    from main import _CORS_HEADERS, _CORS_METHODS, cors_middleware_options

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


EXPLICIT_ORIGIN = "https://cards.example.test"
SECOND_ORIGIN = "https://second.example.test"
FOREIGN_ORIGIN = "https://foreign.example.test"


def _client(cors_origins):
    """Build a small app with the CORS options main.py derives for a value."""
    environ = {} if cors_origins is None else {"CORS_ORIGINS": cors_origins}
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_methods=_CORS_METHODS,
        allow_headers=_CORS_HEADERS,
        **cors_middleware_options(environ),
    )

    @app.get("/api/example")
    def read_example():
        return {"ok": True}

    @app.post("/api/example")
    def write_example():
        return {"ok": True}

    return TestClient(app)


@unittest.skipUnless(DEPS_AVAILABLE, "Backend dependencies are not installed")
class CorsWildcardModeTests(unittest.TestCase):
    def test_unset_or_blank_origins_disable_credentials(self):
        for configured in (
            None,
            "",
            "   ",
            ",",
            " , ,",
            "*",
            "*, " + EXPLICIT_ORIGIN,
        ):
            with self.subTest(configured=configured):
                response = _client(configured).options(
                    "/api/example",
                    headers={
                        "Origin": EXPLICIT_ORIGIN,
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.headers.get("access-control-allow-origin"), "*"
                )
                self.assertNotIn(
                    "access-control-allow-credentials", response.headers
                )

    def test_wildcard_simple_request_disables_credentials(self):
        response = _client(None).get(
            "/api/example", headers={"Origin": EXPLICIT_ORIGIN}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("access-control-allow-origin"), "*")
        self.assertNotIn("access-control-allow-credentials", response.headers)


@unittest.skipUnless(DEPS_AVAILABLE, "Backend dependencies are not installed")
class CorsExplicitOriginModeTests(unittest.TestCase):
    def preflight(self, client, origin=EXPLICIT_ORIGIN):
        return client.options(
            "/api/example",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )

    def test_configured_origins_are_echoed_with_credentials(self):
        for configured in (
            EXPLICIT_ORIGIN,
            f" {EXPLICIT_ORIGIN} ",
            f"{EXPLICIT_ORIGIN},{SECOND_ORIGIN}",
            f"{EXPLICIT_ORIGIN}, {SECOND_ORIGIN}",
        ):
            with self.subTest(configured=configured):
                response = self.preflight(_client(configured))

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.headers.get("access-control-allow-origin"),
                    EXPLICIT_ORIGIN,
                )
                self.assertEqual(
                    response.headers.get("access-control-allow-credentials"),
                    "true",
                )

    def test_unlisted_origin_gets_no_cors_grant(self):
        response = self.preflight(_client(EXPLICIT_ORIGIN), origin=FOREIGN_ORIGIN)

        # Starlette's 400 body still carries its preflight headers, but without
        # an Access-Control-Allow-Origin header the browser grants nothing.
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_simple_response_echoes_configured_origin(self):
        response = _client(EXPLICIT_ORIGIN).get(
            "/api/example", headers={"Origin": EXPLICIT_ORIGIN}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("access-control-allow-origin"), EXPLICIT_ORIGIN
        )
        self.assertEqual(
            response.headers.get("access-control-allow-credentials"), "true"
        )


@unittest.skipUnless(DEPS_AVAILABLE, "Backend dependencies are not installed")
class InstalledCorsMiddlewareTests(unittest.TestCase):
    def test_application_middleware_uses_the_resolver(self):
        import main

        middleware = next(
            entry
            for entry in main.app.user_middleware
            if entry.cls.__name__ == "CORSMiddleware"
        )
        expected = main.cors_middleware_options()

        self.assertEqual(
            middleware.kwargs["allow_origins"], expected["allow_origins"]
        )
        self.assertEqual(
            middleware.kwargs["allow_credentials"], expected["allow_credentials"]
        )
        self.assertEqual(middleware.kwargs["allow_methods"], main._CORS_METHODS)
        self.assertEqual(middleware.kwargs["allow_headers"], main._CORS_HEADERS)


if __name__ == "__main__":
    unittest.main()
