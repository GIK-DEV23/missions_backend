from unittest.mock import patch

from django.core import mail
from django.test import SimpleTestCase, override_settings

from base import emails


class _ApiError(Exception):
    def __init__(self, status_code):
        super().__init__("status {}".format(status_code))
        self.status_code = status_code


def _send(**kwargs):
    return emails.send_templated_email(
        to="someone@example.com",
        subject="Reset your password",
        template="password_reset",
        context={"first_name": "Mary", "email": "someone@example.com",
                 "reset_url": "https://example.com/r?token=t", "ttl_minutes": 30},
        **kwargs,
    )


@patch("base.emails.time.sleep")
class DeliveryRetryTests(SimpleTestCase):
    def test_transient_failure_is_retried(self, sleep):
        with patch("base.emails.EmailMultiAlternatives.send", side_effect=[_ApiError(503), _ApiError(None), 1]) as send:
            self.assertTrue(emails._deliver(emails._build_message(
                "a@example.com", "s", "password_changed", {"changed_at": None}, None), "password_changed"))
        self.assertEqual(send.call_count, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], list(emails.RETRY_DELAYS_SECONDS))

    def test_gives_up_after_last_attempt(self, sleep):
        with patch("base.emails.EmailMultiAlternatives.send", side_effect=_ApiError(500)) as send:
            self.assertFalse(emails._deliver(emails._build_message(
                "a@example.com", "s", "password_changed", {"changed_at": None}, None), "password_changed"))
        self.assertEqual(send.call_count, len(emails.RETRY_DELAYS_SECONDS) + 1)

    def test_rejection_is_not_retried(self, sleep):
        with patch("base.emails.EmailMultiAlternatives.send", side_effect=_ApiError(422)) as send:
            self.assertFalse(emails._deliver(emails._build_message(
                "a@example.com", "s", "password_changed", {"changed_at": None}, None), "password_changed"))
        self.assertEqual(send.call_count, 1)
        sleep.assert_not_called()

    def test_rate_limit_is_retried(self, sleep):
        with patch("base.emails.EmailMultiAlternatives.send", side_effect=[_ApiError(429), 1]) as send:
            self.assertTrue(emails._deliver(emails._build_message(
                "a@example.com", "s", "password_changed", {"changed_at": None}, None), "password_changed"))
        self.assertEqual(send.call_count, 2)


class BackgroundSendTests(SimpleTestCase):
    def tearDown(self):
        if emails._executor is not None:
            emails._executor.shutdown(wait=True)
            emails._executor = None

    def test_inline_when_async_off(self):
        with override_settings(EMAIL_SEND_ASYNC=False):
            self.assertTrue(_send())
        self.assertEqual(len(mail.outbox), 1)

    def test_async_queues_and_sends_off_the_request_thread(self):
        with override_settings(EMAIL_SEND_ASYNC=True):
            self.assertTrue(_send())
            emails._executor.shutdown(wait=True)  # let the worker finish
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("token=t", mail.outbox[0].body)

    def test_async_does_not_block_on_a_slow_provider(self):
        import threading
        release = threading.Event()
        with override_settings(EMAIL_SEND_ASYNC=True), \
                patch("base.emails.EmailMultiAlternatives.send", side_effect=lambda **kw: release.wait(5)):
            self.assertTrue(_send())  # returns while the worker is still "sending"
            release.set()
            emails._executor.shutdown(wait=True)

    def test_template_error_returns_false_without_queueing(self):
        with override_settings(EMAIL_SEND_ASYNC=True):
            self.assertFalse(emails.send_templated_email(
                to="a@example.com", subject="s", template="does_not_exist"))
        self.assertIsNone(emails._executor)
