import io
import json
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from PIL import Image

from authentication.utils import get_auth_for_user
from base.utils.exceptions import CustomValidationError
from users import services
from users.constants import GenderType
from users.models import User


class SelfServeProfileTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="profile@example.com",
            password="pass1234",
            username="profileuser",
            first_name="Profile",
            last_name="User",
        )

    def test_update_sets_new_fields(self):
        updated = services.update_own_profile(self.user, {
            "phone_number": "+254700000030",
            "church": "GIK Church",
            "bio": "Loves outreach.",
            "emergency_contact_name": "Jane Doe",
            "emergency_contact_phone": "+254700000031",
        })
        self.assertEqual(str(updated.phone_number), "+254700000030")
        self.assertEqual(updated.church, "GIK Church")
        self.assertEqual(updated.bio, "Loves outreach.")

    def test_update_stores_saved_partner(self):
        updated = services.update_own_profile(self.user, {
            "saved_partner": {
                "name": "John Doe",
                "gender": GenderType.MALE,
                "traveling_from": "Nairobi",
                "dietary": "Vegetarian",
            }
        })
        self.assertEqual(updated.saved_partner["name"], "John Doe")

    def test_update_can_clear_a_field(self):
        services.update_own_profile(self.user, {"bio": "Initial bio"})
        updated = services.update_own_profile(self.user, {"bio": None})
        self.assertIsNone(updated.bio)

    def test_to_dict_omits_phone_when_unset(self):
        data = self.user.to_dict()
        self.assertIsNone(data["phone_number"])
        self.assertIsNone(data["emergency_contact_phone"])

    def test_full_clean_rejects_invalid_data(self):
        with self.assertRaises(CustomValidationError):
            services.update_own_profile(self.user, {"phone_number": "not-a-phone-number"})


def _png(name="photo.png", size=(64, 64)):
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class SelfServeProfilePhotoApiTests(TestCase):
    """PATCH /api/users/me/ accepts JSON (unchanged) and multipart with a photo."""

    URL = "/api/users/me/"

    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.user = User.objects.create_user(
            email="photo@example.com", password="pass1234", username="photouser",
            first_name="Photo", last_name="User",
        )
        token = get_auth_for_user(self.user)["access_token"]
        self.auth = {"HTTP_AUTHORIZATION": "Bearer {}".format(token)}

    def _patch_multipart(self, data):
        return self.client.patch(
            self.URL, data=encode_multipart(BOUNDARY, data),
            content_type=MULTIPART_CONTENT, **self.auth,
        )

    def test_json_update_still_works(self):
        res = self.client.patch(
            self.URL, data=json.dumps({"church": "GIK Church"}),
            content_type="application/json", **self.auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["church"], "GIK Church")

    def test_multipart_uploads_photo_and_fields(self):
        res = self._patch_multipart({
            "profile_photo": _png(),
            "bio": "Loves outreach.",
            "saved_partner": json.dumps({
                "name": "John Doe", "gender": GenderType.MALE,
                "traveling_from": "Nairobi", "dietary": "None",
            }),
        })
        self.assertEqual(res.status_code, 200, res.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.profile_photo.name.startswith("users/photos/"))
        self.assertTrue(self.user.profile_photo.storage.exists(self.user.profile_photo.name))
        self.assertEqual(self.user.bio, "Loves outreach.")
        self.assertEqual(self.user.saved_partner["name"], "John Doe")
        self.assertIn(self.user.profile_photo.url, res.json()["profile_photo"])

    def test_new_photo_replaces_and_deletes_old_one(self):
        self._patch_multipart({"profile_photo": _png("one.png")})
        self.user.refresh_from_db()
        old = self.user.profile_photo.name
        res = self._patch_multipart({"profile_photo": _png("two.png")})
        self.assertEqual(res.status_code, 200, res.content)
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.profile_photo.name, old)
        self.assertFalse(self.user.profile_photo.storage.exists(old))

    def test_text_only_multipart_keeps_photo(self):
        self._patch_multipart({"profile_photo": _png()})
        self.user.refresh_from_db()
        photo = self.user.profile_photo.name
        res = self._patch_multipart({"church": "New Church"})
        self.assertEqual(res.status_code, 200, res.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.profile_photo.name, photo)
        self.assertEqual(self.user.church, "New Church")

    def test_rejects_non_image_file(self):
        bad = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
        res = self._patch_multipart({"profile_photo": bad})
        self.assertEqual(res.status_code, 422, res.content)
        self.assertIn("not allowed", res.json()["detail"])
        self.user.refresh_from_db()
        self.assertFalse(self.user.profile_photo)

    def test_invalid_field_value_is_422(self):
        res = self.client.patch(
            self.URL, data=json.dumps({"saved_partner": {"name": "x"}}),
            content_type="application/json", **self.auth,
        )
        self.assertEqual(res.status_code, 422, res.content)

    def test_requires_login(self):
        res = self.client.patch(self.URL, data="{}", content_type="application/json")
        self.assertEqual(res.status_code, 401)
    def test_photo_post_replaces_photo_uploaded_by_patch(self):
        res = self._patch_multipart({"profile_photo": _png("original.png")})
        self.assertEqual(res.status_code, 200, res.content)
        self.user.refresh_from_db()
        old_photo = self.user.profile_photo.name

        res = self.client.post(
            "/api/users/me/photo/",
            {"profile_photo": _png("replacement.png")},
            **self.auth,
        )

        self.assertEqual(res.status_code, 200, res.content)
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.profile_photo.name, old_photo)
        self.assertFalse(self.user.profile_photo.storage.exists(old_photo))
        self.assertTrue(self.user.profile_photo.storage.exists(self.user.profile_photo.name))
        self.assertIn(self.user.profile_photo.url, res.json()["profile_photo"])

    def test_photo_post_requires_login(self):
        res = self.client.post("/api/users/me/photo/", {"profile_photo": _png()})
        self.assertEqual(res.status_code, 401)


class AdminCreateUserTests(TestCase):
    """POST /api/users/create/ generates the password and emails it."""

    URL = "/api/users/create/"

    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="boss@example.com", password="pass12345", first_name="Grace", last_name="Admin",
        )
        token = get_auth_for_user(self.admin)["access_token"]
        self.auth = {"HTTP_AUTHORIZATION": "Bearer {}".format(token)}

    def test_create_user_emails_generated_password(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(self.URL, data={
                "email": "New.Person@example.com", "first_name": "New", "last_name": "Person",
                "user_type": "missioner",
            }, **self.auth)
        self.assertEqual(res.status_code, 201, res.content)
        self.assertNotIn("password", res.json())

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["new.person@example.com"])
        password = message.body.split("Password: ")[1].split()[0]
        self.assertIn("by Grace Admin", message.body)

        user = User.objects.get(email="new.person@example.com")
        self.assertTrue(user.check_password(password))
        html = message.alternatives[0][0]
        # Each character is its own tile, so the password isn't one string in the HTML.
        self.assertIn(">{}<".format(password[0]), html)

    def test_failed_create_sends_no_email(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            # No first_name: the model rejects it.
            res = self.client.post(self.URL, data={"email": "nobody@example.com"}, **self.auth)
        self.assertIn(res.status_code, (400, 422), res.content)
        self.assertFalse(User.objects.filter(email="nobody@example.com").exists())
        self.assertEqual(len(mail.outbox), 0)
