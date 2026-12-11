"""Content-type handling for catalogue-card manual artwork.

A catalogue card can carry a manually supplied fallback ``custom_image_url``.
That artwork is served from the API origin, so it must accept the same raster
types as a manually created custom card instead of any ``image/*`` payload.
"""

import unittest
from unittest.mock import patch

try:
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.images import (
        _ALLOWED_CUSTOM_IMAGE_TYPES,
        _content_type_allowed,
        _get_or_fetch_custom_image,
        get_card_image,
    )
    from database import Base
    from models import Card, ImageCache, Setting

    DEPS = True
except ModuleNotFoundError:  # pragma: no cover - lightweight environments
    DEPS = False


def _sqlite_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine)()


class _FakeResponse:
    def __init__(self, content_type, body=b"raster"):
        self.is_redirect = False
        self.headers = {"content-type": content_type}
        self._body = body

    def raise_for_status(self):
        return None

    def iter_bytes(self):
        yield self._body


class _FakeStream:
    def __init__(self, response):
        self._response = response

    def __enter__(self):
        return self._response

    def __exit__(self, *exc):
        return False


class _FakeClient:
    def __init__(self, response):
        self._response = response

    def stream(self, method, url):
        return _FakeStream(self._response)


def _patched_fetch(response):
    """Patch the outbound custom-image client to return ``response``."""

    return (
        patch("api.images._custom_image_client", _FakeClient(response)),
        patch("api.images.validate_public_https_image_url", side_effect=lambda url: url),
    )


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy not installed in this environment")
class ContentTypeAllowlistTests(unittest.TestCase):
    def test_parameters_and_case_do_not_change_the_base_type(self):
        allowed = _ALLOWED_CUSTOM_IMAGE_TYPES
        self.assertTrue(_content_type_allowed("image/PNG; charset=binary", allowed))
        self.assertTrue(_content_type_allowed(" IMAGE/WebP ", allowed))
        self.assertFalse(_content_type_allowed("image/svg+xml", allowed))
        self.assertFalse(_content_type_allowed(None, allowed))

    def test_without_an_allowlist_any_image_type_is_accepted(self):
        self.assertTrue(_content_type_allowed("image/svg+xml", None))
        self.assertFalse(_content_type_allowed("text/html", None))


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy not installed in this environment")
class CachedCatalogueArtworkTests(unittest.TestCase):
    def setUp(self):
        self.engine, self.db = _sqlite_db()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_a_cached_svg_is_replaced_by_a_raster_fetch(self):
        key = "card:catalogue-1:large:custom"
        self.db.add(
            ImageCache(
                image_key=key,
                data=b"<svg onload=alert(1)></svg>",
                content_type="image/svg+xml",
            )
        )
        self.db.commit()

        client_patch, url_patch = _patched_fetch(_FakeResponse("image/png", b"raster"))
        with client_patch, url_patch:
            data, content_type = _get_or_fetch_custom_image(
                self.db,
                key,
                "https://assets.example.test/fallback.svg",
                allowed_content_types=_ALLOWED_CUSTOM_IMAGE_TYPES,
            )

        self.assertEqual(data, b"raster")
        self.assertEqual(content_type, "image/png")
        stored = self.db.query(ImageCache).filter(ImageCache.image_key == key).one()
        self.assertEqual(stored.content_type, "image/png")

    def test_a_cached_svg_is_not_returned_when_the_refetch_is_also_non_raster(self):
        key = "card:catalogue-2:large:custom"
        self.db.add(
            ImageCache(
                image_key=key,
                data=b"<svg></svg>",
                content_type="image/svg+xml",
            )
        )
        self.db.commit()

        client_patch, url_patch = _patched_fetch(
            _FakeResponse("image/svg+xml", b"<svg></svg>")
        )
        with client_patch, url_patch:
            with self.assertRaises(HTTPException) as context:
                _get_or_fetch_custom_image(
                    self.db,
                    key,
                    "https://assets.example.test/fallback.svg",
                    allowed_content_types=_ALLOWED_CUSTOM_IMAGE_TYPES,
                )

        self.assertEqual(context.exception.status_code, 502)


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy not installed in this environment")
class CatalogueArtworkRouteTests(unittest.TestCase):
    def setUp(self):
        self.engine, self.db = _sqlite_db()
        self.db.add(Setting(key="tcgdex_sync_languages", value="en"))
        self.db.add(
            Card(
                id="catalogue-route-1",
                name="Bulbasaur",
                set_id="catalogue",
                number="1",
                lang="en",
                custom_image_url="https://assets.example.test/fallback.svg",
            )
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_the_catalogue_fallback_branch_passes_the_raster_allowlist(self):
        captured = {}

        def fake_fetch(_db, key, url, **kwargs):
            captured.update(kwargs)
            return b"raster", "image/png"

        with patch("api.images._get_or_fetch_custom_image", side_effect=fake_fetch):
            response = get_card_image("catalogue-route-1", "large", db=self.db)

        self.assertEqual(response.status_code, 200)
        allowed = captured.get("allowed_content_types")
        self.assertIsNotNone(allowed)
        self.assertIn("image/png", allowed)
        self.assertNotIn("image/svg+xml", allowed)

    def test_a_non_raster_fallback_falls_back_to_the_card_back(self):
        client_patch, url_patch = _patched_fetch(
            _FakeResponse("image/svg+xml", b"<svg></svg>")
        )
        with client_patch, url_patch:
            response = get_card_image("catalogue-route-1", "large", db=self.db)

        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], "/cardback.jpg")

    def test_manual_artwork_is_sandboxed_when_opened_as_a_document(self):
        client_patch, url_patch = _patched_fetch(_FakeResponse("image/png", b"raster"))
        with client_patch, url_patch:
            response = get_card_image("catalogue-route-1", "large", db=self.db)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-security-policy"], "sandbox")

    def test_api_artwork_is_not_sandboxed(self):
        self.db.add(
            Card(
                id="catalogue-route-2",
                name="Charmander",
                set_id="catalogue",
                number="2",
                lang="en",
                images_large="https://assets.example.test/api-large.webp",
            )
        )
        self.db.commit()

        with patch("api.images._get_or_fetch", return_value=(b"api", "image/webp")):
            response = get_card_image("catalogue-route-2", "large", db=self.db)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("content-security-policy", response.headers)


if __name__ == "__main__":
    unittest.main()
