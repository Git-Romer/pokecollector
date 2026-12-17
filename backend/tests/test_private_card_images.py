"""Private artwork must use the same authentication and ownership as card data."""
from datetime import timedelta
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.images import router
from database import Base, get_db
from models import Binder, BinderCard, Card, CardImageOverride, Setting, User
from services.auth import create_access_token


class PrivateCardImageTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.db.add_all([
            User(id=1, username='owner', role='admin', is_active=True),
            User(id=2, username='other', role='trainer', is_active=True),
            User(id=3, username='disabled', role='trainer', is_active=False),
            Setting(key='tcgdex_sync_languages', value='en'),
            Card(id='custom-private', name='Private', is_custom=True, custom_owner_id=1,
                 images_small='https://assets.example.test/private.png'),
            Card(id='custom-shared', name='Shared', is_custom=True, custom_owner_id=1,
                 is_shared_template=True, images_small='https://assets.example.test/shared.png'),
            Card(id='official_en', name='Official', lang='en', images_small='https://assets.example.test/official.webp'),
        ])
        self.db.commit()
        app = FastAPI()
        app.include_router(router, prefix='/api/images')
        def db_override():
            yield self.db
        app.dependency_overrides[get_db] = db_override
        self.client = TestClient(app)
        self.fetch = patch('api.images._get_or_fetch_custom_image', return_value=(b'private-art', 'image/png')).start()
        self.mode = patch('api.auth.multi_user_enabled', return_value=True).start()

    def tearDown(self):
        patch.stopall()
        self.client.close()
        self.db.close()
        self.engine.dispose()

    def get(self, card='custom-private', user=None, token=None, **headers):
        if token is not None or user is not None:
            headers['Authorization'] = 'Bearer ' + (token if token is not None else create_access_token({'sub': str(user)}))
        return self.client.get(f'/api/images/card/{card}/small', headers=headers, follow_redirects=False)

    def test_anonymous_cannot_read_private_image_even_with_validator(self):
        response = self.get(**{'If-None-Match': '*'})
        self.assertEqual(response.status_code, 401)
        self.fetch.assert_not_called()

    def override_get(self, user=None, token=None, **headers):
        override_id = '00000000-0000-4000-8000-000000000001'
        if not self.db.get(CardImageOverride, override_id):
            self.db.add(CardImageOverride(id=override_id, user_id=1, card_id='official_en', url='https://images.example.test/personal.webp'))
            self.db.commit()
        if user is not None or token is not None:
            headers['Authorization'] = 'Bearer ' + (token if token is not None else create_access_token({'sub': str(user)}))
        return self.client.get(f'/api/images/card-override/{override_id}', headers=headers, follow_redirects=False)

    def test_personal_fallback_denies_anonymous_before_cache_or_conditional_response(self):
        self.assertEqual(self.override_get(**{'If-None-Match': '*'}).status_code, 401)
        self.fetch.assert_not_called()

    def test_personal_fallback_denies_other_account_before_fetch(self):
        self.assertEqual(self.override_get(user=2).status_code, 404)
        self.fetch.assert_not_called()

    def test_personal_fallback_owner_receives_sandboxed_private_bytes(self):
        response = self.override_get(user=1)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'private-art')
        self.assertEqual(response.headers['cache-control'], 'private, no-store')
        self.assertEqual(response.headers['content-security-policy'], 'sandbox')

    def test_personal_fallback_rejects_expired_and_inactive_sessions(self):
        for token in ('not-a-session', create_access_token({'sub': '1'}, expires_delta=timedelta(seconds=-5)), create_access_token({'sub': '3'})):
            self.assertEqual(self.override_get(token=token).status_code, 401)
        self.fetch.assert_not_called()

    def test_personal_fallback_keeps_single_user_access(self):
        self.mode.return_value = False
        self.assertEqual(self.override_get().status_code, 200)

    def test_owner_can_render_private_image_without_public_caching(self):
        response = self.get(user=1)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'private-art')
        self.assertEqual(response.headers['cache-control'], 'private, no-store')

    def test_other_user_cannot_read_private_image(self):
        self.assertEqual(self.get(user=2).status_code, 404)
        self.fetch.assert_not_called()

    def test_shared_template_requires_login_but_not_ownership(self):
        self.assertEqual(self.get('custom-shared').status_code, 401)
        self.assertEqual(self.get('custom-shared', user=2).status_code, 200)

    def test_invalid_expired_and_inactive_sessions_are_rejected(self):
        expired = create_access_token({'sub': '1'}, expires_delta=timedelta(seconds=-5))
        for token in ('not-a-session', expired, create_access_token({'sub': '3'})):
            with self.subTest(token_kind=token[:4]):
                self.assertEqual(self.get(token=token).status_code, 401)
        self.fetch.assert_not_called()

    def test_public_catalogue_images_do_not_acquire_login_requirement(self):
        with patch('api.images._get_or_fetch', return_value=(b'official', 'image/webp')):
            self.assertEqual(self.get('official_en').status_code, 200)

    def test_single_user_mode_keeps_existing_implicit_admin_access(self):
        self.mode.return_value = False
        self.assertEqual(self.get().status_code, 200)

    def test_explicit_public_binder_sharing_remains_readable_and_revocable(self):
        owner = self.db.get(User, 1)
        owner.is_profile_public = True
        owner.public_handle = 'owner'
        self.db.add(Setting(key='public_profiles_enabled', value='true'))
        binder = Binder(name='Public binder', user_id=1, binder_type='collection', is_public=True)
        self.db.add(binder)
        self.db.flush()
        self.db.add(BinderCard(binder_id=binder.id, card_id='custom-private'))
        self.db.commit()
        self.assertEqual(self.get().status_code, 200)
        binder.is_public = False
        self.db.commit()
        self.assertEqual(self.get().status_code, 401)
        binder.is_public = True
        owner.is_profile_public = False
        self.db.commit()
        self.assertEqual(self.get().status_code, 401)
        owner.is_profile_public = True
        self.db.query(Setting).filter(Setting.key == 'public_profiles_enabled').one().value = 'false'
        self.db.commit()
        self.assertEqual(self.get().status_code, 401)

    def test_unsharing_and_disabling_owner_take_effect_before_serving(self):
        self.assertEqual(self.get('custom-shared', user=2).status_code, 200)
        card = self.db.get(Card, 'custom-shared')
        card.is_shared_template = False
        self.db.commit()
        self.assertEqual(self.get('custom-shared', user=2).status_code, 404)
        self.db.get(User, 1).is_active = False
        self.db.commit()
        self.assertEqual(self.get(user=1).status_code, 401)
