import re
from unittest.mock import MagicMock, patch
from datetime import timedelta

from django.core import mail
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils import timezone

from authentication import services
from authentication.backends.google import (
    GoogleAuthBackend,
    credential_kwarg_for_token,
)
from authentication.models import PasswordResetToken
from authentication.permissions import JWTCustomAuth
from authentication.utils import authenticate_social_user, get_auth_for_user
from base.utils.exceptions import CustomValidationError, ForbiddenError
from users.models import AuthProvider, User, UserAuthProvider


class GoogleTokenKindTests(SimpleTestCase):
    def test_jwt_is_verified_as_id_token(self):
        jwt = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxIn0.signature"
        self.assertEqual(credential_kwarg_for_token(jwt), "id_token")

    def test_opaque_google_access_token_uses_userinfo(self):
        self.assertEqual(
            credential_kwarg_for_token("ya29.a0AfH6SMBexample"),
            "access_token",
        )


class GoogleAuthBackendTests(SimpleTestCase):
    def setUp(self):
        self.backend = GoogleAuthBackend(
            config={"client_id": "our-client.apps.googleusercontent.com"}
        )

    @patch("authentication.backends.google.id_token.verify_oauth2_token")
    def test_id_token_requires_verified_email(self, verify):
        verify.return_value = {
            "sub": "google-sub",
            "email": "a@example.com",
            "email_verified": False,
        }
        ok, _, err = self.backend._authenticate_with_id_token("jwt")
        self.assertFalse(ok)
        self.assertEqual(err, "Google email is not verified")

    @patch("authentication.backends.google.requests.get")
    def test_access_token_rejects_foreign_audience(self, get):
        tokeninfo = MagicMock()
        tokeninfo.json.return_value = {
            "azp": "other-app.apps.googleusercontent.com",
            "aud": "other-app.apps.googleusercontent.com",
            "sub": "google-sub",
        }
        get.return_value = tokeninfo
        ok, _, err = self.backend._authenticate_with_access_token("ya29.x")
        self.assertFalse(ok)
        self.assertIn("not issued to this application", err)
        get.assert_called_once()

    @patch("authentication.backends.google.requests.get")
    def test_access_token_accepts_our_azp_when_email_verified(self, get):
        tokeninfo = MagicMock()
        tokeninfo.json.return_value = {
            "azp": "our-client.apps.googleusercontent.com",
            "aud": "https://www.googleapis.com/oauth2/v3/userinfo",
            "sub": "google-sub",
            "email_verified": "true",
        }
        userinfo = MagicMock()
        userinfo.json.return_value = {
            "sub": "google-sub",
            "email": "a@example.com",
            "email_verified": True,
            "given_name": "Ada",
        }
        get.side_effect = [tokeninfo, userinfo]
        ok, data, err = self.backend._authenticate_with_access_token("ya29.x")
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(data["email"], "a@example.com")

    @patch("authentication.backends.google.requests.get")
    @patch("authentication.backends.google.id_token.verify_oauth2_token")
    def test_jwt_access_token_falls_back_to_introspection(self, verify, get):
        verify.side_effect = ValueError("Token is not an ID token")
        tokeninfo = MagicMock()
        tokeninfo.json.return_value = {
            "azp": "our-client.apps.googleusercontent.com",
            "aud": "our-client.apps.googleusercontent.com",
            "sub": "google-sub",
        }
        userinfo = MagicMock()
        userinfo.json.return_value = {
            "sub": "google-sub",
            "email": "a@example.com",
            "email_verified": True,
        }
        get.side_effect = [tokeninfo, userinfo]
        request = RequestFactory().post("/api/auth/social")
        ok, data, err = self.backend.authenticate(request, id_token="a.b.c")
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(data["provider_user_id"], "google-sub")


class DisabledAccountAuthTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="google-user@example.com",
            password="pass1234",
            username="googleuser",
            first_name="Google",
            last_name="User",
        )
        self.provider = AuthProvider.objects.create(
            name="google",
            display_name="Google",
            backend_class="authentication.backends.google.GoogleAuthBackend",
        )
        UserAuthProvider.objects.create(
            user=self.user,
            provider=self.provider,
            provider_user_id="google-sub-1",
            provider_email=self.user.email,
        )

    def test_social_login_rejects_inactive_user_linked_by_sub(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        with self.assertRaises(ForbiddenError):
            authenticate_social_user(
                "google", "google-sub-1", "google-user@example.com", {}
            )

    def test_jwt_auth_rejects_inactive_user(self):
        tokens = get_auth_for_user(self.user)
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        request = RequestFactory().get(
            "/api/users/me/",
            HTTP_AUTHORIZATION="Bearer {}".format(tokens["access_token"]),
        )
        self.assertIsNone(JWTCustomAuth().authenticate(request, tokens["access_token"]))


class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="reset-me@example.com",
            password="OldPassword123!",
            username="resetme",
            first_name="Reset",
            last_name="Me",
        )

    def _issue_and_capture_token(self, email="reset-me@example.com"):
        mail.outbox = []
        services.request_password_reset(email)
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        return re.search(r"token=([\w-]+)", body).group(1)

    def test_request_reset_sends_email_for_known_user(self):
        services.request_password_reset("reset-me@example.com")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.user.email, mail.outbox[0].to)

    def test_request_reset_silent_for_unknown_email(self):
        services.request_password_reset("nobody@example.com")
        self.assertEqual(len(mail.outbox), 0)

    def test_reset_password_with_valid_token_succeeds(self):
        raw_token = self._issue_and_capture_token()
        services.reset_password(raw_token, "BrandNewPassword456!")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("BrandNewPassword456!"))

    def test_token_is_single_use(self):
        raw_token = self._issue_and_capture_token()
        services.reset_password(raw_token, "BrandNewPassword456!")
        with self.assertRaises(CustomValidationError):
            services.reset_password(raw_token, "AnotherPassword789!")

    def test_expired_token_rejected(self):
        raw_token = self._issue_and_capture_token()
        token_hash = services._hash_token(raw_token)
        PasswordResetToken.objects.filter(token_hash=token_hash).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        with self.assertRaises(CustomValidationError):
            services.reset_password(raw_token, "BrandNewPassword456!")

    def test_unknown_token_rejected(self):
        with self.assertRaises(CustomValidationError):
            services.reset_password("not-a-real-token", "BrandNewPassword456!")

    def test_weak_password_rejected(self):
        raw_token = self._issue_and_capture_token()
        with self.assertRaises(CustomValidationError):
            services.reset_password(raw_token, "123")

    def test_successful_reset_invalidates_other_outstanding_tokens(self):
        first_token = self._issue_and_capture_token()
        second_token = self._issue_and_capture_token()
        services.reset_password(second_token, "BrandNewPassword456!")
        with self.assertRaises(CustomValidationError):
            services.reset_password(first_token, "YetAnotherPassword789!")


class TemplatedEmailTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="mail-me@example.com",
            password="OldPassword123!",
            username="mailme",
            first_name="Mary",
            last_name="Wanjiru",
        )

    def test_reset_email_has_html_and_text_parts_with_link(self):
        services.request_password_reset(self.user.email)
        message = mail.outbox[0]
        html = message.alternatives[0][0]
        self.assertIn("https://manage.godinkenyamissions.com/reset-password?token=", message.body)
        self.assertIn("reset-password?token=", html)
        self.assertIn("Hi Mary", html)
        self.assertIn("30 minutes", message.body)

    def test_reset_sends_password_changed_confirmation(self):
        services.request_password_reset(self.user.email)
        token = re.search(r"token=([\w-]+)", mail.outbox[0].body).group(1)
        mail.outbox = []
        services.reset_password(token, "BrandNewPassword456!")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("was changed", mail.outbox[0].subject)

    def test_generated_password_is_strong_and_unambiguous(self):
        from django.contrib.auth.password_validation import validate_password

        for _ in range(50):
            password = services.generate_password()
            self.assertEqual(len(password), services.GENERATED_PASSWORD_LENGTH)
            self.assertTrue(any(c.isupper() for c in password))
            self.assertTrue(any(c.islower() for c in password))
            self.assertTrue(any(c.isdigit() for c in password))
            self.assertFalse(set(password) & set("0O1lI"))
            validate_password(password)

    def test_mail_failure_does_not_raise(self):
        with patch("base.emails.EmailMultiAlternatives.send", side_effect=RuntimeError("down")):
            self.assertFalse(
                services.send_account_created_email(self.user, "Secret123abc")
            )


class ChangePasswordTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="change-me@example.com",
            password="OldPassword123!",
            username="changeme",
        )

    def test_change_password_with_correct_current_password(self):
        services.request_password_reset(self.user.email)
        mail.outbox = []
        services.change_password(self.user, "OldPassword123!", "BrandNewPassword456!")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("BrandNewPassword456!"))
        self.assertFalse(PasswordResetToken.objects.filter(user=self.user, used_at__isnull=True).exists())
        self.assertEqual(len(mail.outbox), 1)

    def test_wrong_current_password_rejected(self):
        with self.assertRaises(CustomValidationError):
            services.change_password(self.user, "wrong", "BrandNewPassword456!")

    def test_weak_new_password_rejected(self):
        with self.assertRaises(CustomValidationError):
            services.change_password(self.user, "OldPassword123!", "123")
