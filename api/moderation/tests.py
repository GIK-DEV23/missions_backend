from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from authentication.utils import authenticate_social_user
from moderation.constants import DeletionStatus
from moderation.models import UserDeletion
from moderation.services import perform_erasure
from users.models import AuthProvider, User, UserAuthProvider


class ErasureUnlinksSocialLoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="erase-me@example.com",
            password="pass1234",
            username="eraseme",
            first_name="Erase",
            last_name="Me",
        )
        self.provider = AuthProvider.objects.create(
            name="google",
            display_name="Google",
            backend_class="authentication.backends.google.GoogleAuthBackend",
        )
        UserAuthProvider.objects.create(
            user=self.user,
            provider=self.provider,
            provider_user_id="google-sub-erase",
            provider_email=self.user.email,
        )

    def test_erasure_deletes_auth_providers_and_google_sub_starts_a_new_user(self):
        deletion = UserDeletion.objects.create(
            user=self.user,
            status=DeletionStatus.DELETION_REQUESTED,
            requested_at=timezone.now(),
            grace_period_ends_at=timezone.now() - timedelta(days=1),
        )
        perform_erasure(deletion)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertFalse(UserAuthProvider.objects.filter(user=self.user).exists())

        new_user, created = authenticate_social_user(
            "google",
            "google-sub-erase",
            "erase-me@example.com",
            {"given_name": "Erase"},
        )
        self.assertTrue(created)
        self.assertNotEqual(new_user.pk, self.user.pk)
        self.assertTrue(new_user.is_active)
