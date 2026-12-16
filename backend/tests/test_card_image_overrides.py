import datetime
import json
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

try:
    from fastapi import HTTPException, Request
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.analytics import get_duplicates, get_top_movers
    from api.auth import delete_user
    from api.cards import get_card, update_card_custom_image
    from api.collection import get_collection, get_user_collection
    from api.images import get_card_override_image
    from api.sets import get_set_checklist
    from database import Base
    from models import Card, CardImageOverride, CollectionItem, ImageCache, PriceHistory, Set, Setting, User
    from schemas import CardCustomImageUpdate, CollectionItemResponse
    from services.analytics import aggregate_species_duplicates
    from services.card_image_overrides import IMAGE_OVERRIDE_PATH_PREFIX

    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:
    API_TEST_DEPS_AVAILABLE = False


def _public_url(value):
    # Tests never resolve a real host: the URL policy is covered elsewhere.
    return value.strip()


def _make_request(headers=None):
    scope = {
        "type": "http",
        "method": "GET",
        "headers": [
            (key.lower().encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ],
    }
    return Request(scope)


class _FakeResponse:
    """Minimal streaming response for exercising the image fetch protocol."""

    def __init__(self, *, status=200, headers=None, chunks=()):
        self.status_code = status
        self.headers = headers or {}
        self._chunks = list(chunks)

    @property
    def is_redirect(self):
        return self.status_code in (301, 302, 303, 307, 308)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_bytes(self):
        yield from self._chunks

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class _FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def stream(self, method, url):
        self.calls.append(url)
        return self._responses.pop(0)


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/SQLAlchemy not installed in this environment")
class CardImageOverrideTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)
        self.db = Session()
        self.trainer = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        self.other_trainer = User(username="misty", hashed_password="x", role="trainer", is_active=True)
        self.admin = User(username="professor", hashed_password="x", role="admin", is_active=True)
        self.db.add_all([
            self.trainer,
            self.other_trainer,
            self.admin,
            Setting(key="tcgdex_sync_languages", value="en"),
            Set(id="sv1_en", tcg_set_id="sv1", name="Scarlet & Violet", lang="en", total=1),
            Card(
                id="sv1-1_en",
                tcg_card_id="sv1-1",
                name="Fallback Card",
                set_id="sv1",
                number="1",
                lang="en",
                is_custom=False,
            ),
        ])
        self.db.commit()
        for user in (self.trainer, self.other_trainer, self.admin):
            self.db.refresh(user)

    def tearDown(self):
        self.db.close()

    def _set_own_image(self, user, url):
        with patch("api.cards.validate_public_https_image_url", side_effect=_public_url):
            return update_card_custom_image(
                "sv1-1_en",
                CardCustomImageUpdate(custom_image_url=url),
                db=self.db,
                current_user=user,
            )

    def _set_shared_image(self, user, url):
        with patch("api.cards.validate_public_https_image_url", side_effect=_public_url):
            return update_card_custom_image(
                "sv1-1_en",
                CardCustomImageUpdate(custom_image_url=url, scope="shared"),
                db=self.db,
                current_user=user,
            )

    def _view(self, user):
        return get_card("sv1-1_en", db=self.db, current_user=user)

    def _override(self):
        return self.db.query(CardImageOverride).one()

    def _get_override_image(self, override, responses, request=None):
        client = _FakeClient(responses)
        validated = []

        def _validate(value):
            validated.append(value)
            return value

        with patch("api.images.validate_public_https_image_url", side_effect=_validate), \
                patch("api.images._custom_image_client", client):
            response = get_card_override_image(override.id, request=request, db=self.db, current_user=self.trainer)
        return response, client, validated

    def _cached_override_keys(self):
        return [
            row.image_key for row in self.db.query(ImageCache).filter(
                ImageCache.image_key.like("card-override:%")
            ).all()
        ]

    def test_two_trainers_keep_separate_images_and_proxy_urls(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        self._set_own_image(self.other_trainer, "https://images.example.test/misty.webp")

        ash = self._view(self.trainer)
        misty = self._view(self.other_trainer)

        self.assertEqual(ash["custom_image_url_override"], "https://images.example.test/ash.webp")
        self.assertEqual(misty["custom_image_url_override"], "https://images.example.test/misty.webp")
        self.assertTrue(ash["custom_image_proxy_url"].startswith(f"{IMAGE_OVERRIDE_PATH_PREFIX}/"))
        self.assertNotEqual(ash["custom_image_proxy_url"], misty["custom_image_proxy_url"])
        # The shared installation-wide fallback was never touched.
        self.assertIsNone(self.db.query(Card).filter(Card.id == "sv1-1_en").one().custom_image_url)

    def test_override_id_in_the_proxy_url_is_a_uuid(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        override = self._override()

        self.assertEqual(UUID(override.id).version, 4)
        self.assertTrue(self._view(self.trainer)["custom_image_proxy_url"].startswith(f"{IMAGE_OVERRIDE_PATH_PREFIX}/{override.id}?v="))

    def test_changing_personal_source_changes_render_url_and_purges_only_its_cache(self):
        first = self._set_own_image(self.trainer, "https://images.example.test/first.webp")
        override_id = self._override().id
        self.db.add_all([
            ImageCache(image_key=f"card-override:{override_id}:old", data=b"old", content_type="image/png"),
            ImageCache(image_key="card-override:other:keep", data=b"keep", content_type="image/png"),
        ])
        self.db.commit()
        second = self._set_own_image(self.trainer, "https://images.example.test/second.webp")
        self.assertNotEqual(first['custom_image_proxy_url'], second['custom_image_proxy_url'])
        self.assertEqual(self._cached_override_keys(), ['card-override:other:keep'])

    def test_trainer_cannot_change_the_shared_fallback(self):
        with patch("api.cards.validate_public_https_image_url", side_effect=_public_url):
            with self.assertRaises(HTTPException) as raised:
                update_card_custom_image(
                    "sv1-1_en",
                    CardCustomImageUpdate(
                        custom_image_url="https://images.example.test/shared.webp",
                        scope="shared",
                    ),
                    db=self.db,
                    current_user=self.trainer,
                )

        self.assertEqual(raised.exception.status_code, 403)
        card = self.db.query(Card).filter(Card.id == "sv1-1_en").one()
        self.assertIsNone(card.custom_image_url)
        self.assertEqual(self.db.query(CardImageOverride).count(), 0)

    def test_admin_can_change_the_shared_fallback(self):
        self._set_shared_image(self.admin, "https://images.example.test/shared.webp")

        card = self.db.query(Card).filter(Card.id == "sv1-1_en").one()
        self.assertEqual(card.custom_image_url, "https://images.example.test/shared.webp")
        trainer_view = self._view(self.trainer)
        self.assertEqual(trainer_view["custom_image_url"], "https://images.example.test/shared.webp")
        self.assertIsNone(trainer_view["custom_image_url_override"])

    def test_clearing_own_image_restores_the_shared_fallback(self):
        self._set_shared_image(self.admin, "https://images.example.test/shared.webp")
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        self._set_own_image(self.trainer, None)

        self.assertEqual(self.db.query(CardImageOverride).count(), 0)
        view = self._view(self.trainer)
        self.assertIsNone(view["custom_image_url_override"])
        self.assertIsNone(view["custom_image_proxy_url"])
        self.assertEqual(view["custom_image_url"], "https://images.example.test/shared.webp")

    def test_override_image_route_serves_owner_raster_bytes(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        override = self._override()

        response, client, validated = self._get_override_image(
            override,
            [_FakeResponse(headers={"content-type": "image/png"}, chunks=[b"manual-art"])],
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, b"manual-art")
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertEqual(client.calls, ["https://images.example.test/ash.webp"])
        self.assertEqual(validated, ["https://images.example.test/ash.webp"])
        self.assertEqual(len(self._cached_override_keys()), 1)

    def test_override_image_route_rejects_non_raster_content(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.svg")
        override = self._override()

        response, client, _ = self._get_override_image(
            override,
            [_FakeResponse(headers={"content-type": "image/svg+xml"}, chunks=[b"<svg/>"])],
        )

        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], "/cardback.jpg")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(self._cached_override_keys(), [])

    def test_override_image_route_streams_until_the_size_cap(self):
        self._set_own_image(self.trainer, "https://images.example.test/huge.png")
        override = self._override()
        megabyte = b"x" * (1024 * 1024)

        response, _, _ = self._get_override_image(
            override,
            [_FakeResponse(headers={"content-type": "image/png"}, chunks=[megabyte] * 9)],
        )

        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], "/cardback.jpg")
        self.assertEqual(self._cached_override_keys(), [])

    def test_override_image_route_follows_a_validated_redirect(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        override = self._override()

        response, client, validated = self._get_override_image(
            override,
            [
                _FakeResponse(status=302, headers={"location": "https://cdn.example.test/ash.webp"}),
                _FakeResponse(headers={"content-type": "image/webp"}, chunks=[b"redirected"]),
            ],
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, b"redirected")
        self.assertEqual(client.calls, [
            "https://images.example.test/ash.webp",
            "https://cdn.example.test/ash.webp",
        ])
        self.assertEqual(validated, [
            "https://images.example.test/ash.webp",
            "https://cdn.example.test/ash.webp",
        ])

    def test_override_image_route_stops_after_the_redirect_limit(self):
        self._set_own_image(self.trainer, "https://images.example.test/loop.webp")
        override = self._override()

        response, client, _ = self._get_override_image(
            override,
            [
                _FakeResponse(status=302, headers={"location": "/next"})
                for _ in range(4)
            ],
        )

        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], "/cardback.jpg")
        self.assertEqual(len(client.calls), 4)
        self.assertEqual(self._cached_override_keys(), [])

    def test_override_image_route_revalidates_cached_bytes(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        override = self._override()

        first, client, _ = self._get_override_image(
            override,
            [_FakeResponse(headers={"content-type": "image/png"}, chunks=[b"manual-art"])],
        )
        self.assertEqual(first.status_code, 200)
        etag = first.headers["etag"]

        second, same_client, _ = self._get_override_image(
            override,
            [],
            request=_make_request({"if-none-match": etag}),
        )

        self.assertEqual(second.status_code, 304)
        self.assertEqual(same_client.calls, [])
        self.assertEqual(len(client.calls), 1)

    def test_unknown_override_id_is_not_found(self):
        with self.assertRaises(HTTPException) as raised:
            get_card_override_image("00000000-0000-4000-8000-000000000000", db=self.db, current_user=self.trainer)
        self.assertEqual(raised.exception.status_code, 404)

    def test_rejects_non_https_image_urls(self):
        with self.assertRaises(HTTPException) as raised:
            update_card_custom_image(
                "sv1-1_en",
                CardCustomImageUpdate(custom_image_url="http://images.example.test/plain.webp"),
                db=self.db,
                current_user=self.trainer,
            )
        self.assertEqual(raised.exception.status_code, 422)
        self.assertEqual(self.db.query(CardImageOverride).count(), 0)

    def test_owner_collection_uses_override_but_other_viewers_do_not(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        self.db.add(CollectionItem(
            card_id="sv1-1_en",
            user_id=self.trainer.id,
            quantity=1,
            condition="NM",
            variant="Normal",
            lang="en",
        ))
        self.db.commit()

        owner_view = get_collection(current_user=self.trainer, db=self.db)
        owner_payload = CollectionItemResponse.model_validate(owner_view[0]).model_dump()
        self.assertEqual(owner_payload["card"]["custom_image_url_override"], "https://images.example.test/ash.webp")
        self.assertTrue(owner_payload["card"]["custom_image_proxy_url"].startswith(f"{IMAGE_OVERRIDE_PATH_PREFIX}/"))

        other_view = get_user_collection(self.trainer.id, current_user=self.other_trainer, db=self.db)
        other_payload = CollectionItemResponse.model_validate(other_view[0]).model_dump()
        self.assertIsNone(other_payload["card"]["custom_image_url_override"])
        self.assertIsNone(other_payload["card"]["custom_image_proxy_url"])

    def test_set_checklist_carries_the_viewers_override(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")

        checklist = get_set_checklist("sv1_en", db=self.db, current_user=self.trainer)
        entry = next(row for row in checklist["cards"] if row["id"] == "sv1-1_en")

        self.assertEqual(entry["custom_image_url_override"], "https://images.example.test/ash.webp")
        self.assertTrue(entry["custom_image_proxy_url"].startswith(f"{IMAGE_OVERRIDE_PATH_PREFIX}/"))

    def test_analytics_payloads_carry_the_viewers_override(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        card = self.db.query(Card).filter(Card.id == "sv1-1_en").one()
        card.dex_ids = [25]
        second = Card(id="sv1-2_en", tcg_card_id="sv1-2", name="Second Print", set_id="sv1",
                      number="2", lang="en", dex_ids=[25], price_trend=2.0)
        third = Card(id="sv1-3_en", tcg_card_id="sv1-3", name="Third Print", set_id="sv1",
                     number="3", lang="en", dex_ids=[25], price_trend=3.0)
        self.db.add_all([
            second,
            third,
            CollectionItem(card_id="sv1-1_en", user_id=self.trainer.id, quantity=2,
                           condition="NM", variant="Normal", lang="en"),
            CollectionItem(card_id=second.id, user_id=self.trainer.id, quantity=1,
                           condition="NM", variant="Normal", lang="en"),
            CollectionItem(card_id=third.id, user_id=self.trainer.id, quantity=1,
                           condition="NM", variant="Normal", lang="en"),
            PriceHistory(card_id="sv1-1_en",
                         date=datetime.date.today() - datetime.timedelta(days=3),
                         price_trend=1.0),
        ])
        self.db.commit()

        duplicates = get_duplicates(price_field="price_trend", db=self.db, current_user=self.trainer)
        duplicate = next(row for row in duplicates if row["card_id"] == "sv1-1_en")
        self.assertEqual(duplicate["custom_image_url_override"], "https://images.example.test/ash.webp")
        self.assertTrue(duplicate["custom_image_proxy_url"].startswith(f"{IMAGE_OVERRIDE_PATH_PREFIX}/"))

        movers = get_top_movers(days=7, price_field="price_trend", db=self.db, current_user=self.trainer)
        mover = next(row for row in movers if row["card_id"] == "sv1-1_en")
        self.assertEqual(mover["custom_image_url_override"], "https://images.example.test/ash.webp")
        self.assertTrue(mover["custom_image_proxy_url"].startswith(f"{IMAGE_OVERRIDE_PATH_PREFIX}/"))

        species = aggregate_species_duplicates(self.db, self.trainer.id)
        printing = next(
            row
            for bucket in species["species"]
            for row in bucket["printings"]
            if row["card_id"] == "sv1-1_en"
        )
        self.assertEqual(printing["custom_image_url_override"], "https://images.example.test/ash.webp")
        self.assertTrue(printing["custom_image_proxy_url"].startswith(f"{IMAGE_OVERRIDE_PATH_PREFIX}/"))

    def test_deleting_a_trainer_purges_cached_override_images(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        override_id = self._override().id
        self.db.add_all([
            ImageCache(image_key=f"card-override:{override_id}:deadbeef", data=b"cached", content_type="image/png"),
            ImageCache(image_key="card-override:someone-else:deadbeef", data=b"keep", content_type="image/png"),
            ImageCache(image_key="unrelated", data=b"keep", content_type="image/png"),
        ])
        self.db.commit()
        trainer_id = self.trainer.id

        with patch("services.scan_trace.revoke_user_traces"):
            result = delete_user(trainer_id, current_user=self.admin, db=self.db)

        self.assertEqual(result, {"message": "User deleted"})
        self.assertEqual(
            self.db.query(CardImageOverride).filter(CardImageOverride.user_id == trainer_id).count(), 0
        )
        keys = {row.image_key for row in self.db.query(ImageCache).all()}
        self.assertNotIn(f"card-override:{override_id}:deadbeef", keys)
        self.assertIn("card-override:someone-else:deadbeef", keys)
        self.assertIn("unrelated", keys)

    def test_custom_cards_use_the_custom_card_editor(self):
        card = Card(id="custom-abc", name="My card", is_custom=True, custom_owner_id=self.trainer.id, lang="en")
        self.db.add(card)
        self.db.commit()

        with self.assertRaises(HTTPException) as raised:
            update_card_custom_image(
                "custom-abc",
                CardCustomImageUpdate(custom_image_url=None),
                db=self.db,
                current_user=self.trainer,
            )
        self.assertEqual(raised.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
