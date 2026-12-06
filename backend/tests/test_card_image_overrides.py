import unittest
from unittest.mock import patch
from uuid import UUID

try:
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.cards import get_card, update_card_custom_image
    from api.collection import get_collection, get_user_collection
    from api.images import get_card_override_image
    from database import Base
    from models import Card, CardImageOverride, CollectionItem, Setting, User
    from schemas import CardCustomImageUpdate, CollectionItemResponse
    from services.card_image_overrides import IMAGE_OVERRIDE_PATH_PREFIX

    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:
    API_TEST_DEPS_AVAILABLE = False


def _public_url(value):
    # Tests never resolve a real host: the URL policy is covered elsewhere.
    return value.strip()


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
        override = self.db.query(CardImageOverride).filter(
            CardImageOverride.user_id == self.trainer.id
        ).one()

        self.assertEqual(UUID(override.id).version, 4)
        self.assertEqual(self._view(self.trainer)["custom_image_proxy_url"], f"{IMAGE_OVERRIDE_PATH_PREFIX}/{override.id}")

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

    def test_override_image_route_serves_bytes_without_authentication(self):
        self._set_own_image(self.trainer, "https://images.example.test/ash.webp")
        override = self.db.query(CardImageOverride).one()

        with patch("api.images._get_or_fetch_custom_image", return_value=(b"manual-art", "image/png")):
            response = get_card_override_image(override.id, db=self.db)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, b"manual-art")
        self.assertEqual(response.headers["cache-control"], "private, no-cache")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")

    def test_unknown_override_id_is_not_found(self):
        with self.assertRaises(HTTPException) as raised:
            get_card_override_image("00000000-0000-4000-8000-000000000000", db=self.db)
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
