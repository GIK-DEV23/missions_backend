"""Templated transactional email.

Every email has an HTML and a plain-text template under templates/emails/
(<name>.html and <name>.txt), both rendered from the same context. Sending
goes through Django's mail API, so the backend (Resend in production, the
console locally, memory in tests) comes from settings.EMAIL_BACKEND.

Emails are rendered in the caller, so a template error shows up at once,
then handed to a small thread pool that talks to Resend and retries, so a
slow or failing mail provider never holds up the request. With
EMAIL_SEND_ASYNC off (the default under tests) they are sent inline.
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional
from urllib.parse import urlparse

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils import timezone

logger = logging.getLogger(__name__)

# Waits between attempts; one attempt more than there are waits.
RETRY_DELAYS_SECONDS = (2, 10)

# Two workers is plenty for transactional mail and keeps Resend's rate limit
# (a few requests a second) out of reach. Created on first use.
_executor = None


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="email")
    return _executor


def _base_context() -> dict:
    return {
        "site_url": settings.SITE_URL,
        "site_domain": urlparse(settings.SITE_URL).netloc or settings.SITE_URL,
        "support_email": settings.SUPPORT_EMAIL,
        "login_url": settings.LOGIN_URL_FOR_EMAILS,
        "year": timezone.now().year,
    }


def render_email(template: str, context: Optional[dict] = None) -> tuple[str, str]:
    """Return (text, html) for templates/emails/<template>.{txt,html}."""
    ctx = {**_base_context(), **(context or {})}
    text = render_to_string("emails/{}.txt".format(template), ctx)
    html = render_to_string("emails/{}.html".format(template), ctx)
    return text, html


def _build_message(to, subject, template, context, tags) -> EmailMultiAlternatives:
    text, html = render_email(template, context)
    message = EmailMultiAlternatives(
        subject=subject,
        body=text,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to],
        reply_to=[settings.EMAIL_REPLY_TO] if settings.EMAIL_REPLY_TO else None,
    )
    message.attach_alternative(html, "text/html")
    # Resend shows these tags in its dashboard (ignored by other backends).
    message.tags = tags or [template]
    return message


def _is_retryable(exc: Exception) -> bool:
    """Network errors, 5xx and 429 may pass on a retry; any other answer from
    Resend (unverified domain, bad address, bad key) won't."""
    status = getattr(exc, "status_code", None)
    return status is None or status == 429 or status >= 500


def _deliver(message: EmailMultiAlternatives, template: str, delays=RETRY_DELAYS_SECONDS) -> bool:
    """Send, retrying after each delay. Logs and returns False if every
    attempt fails; never raises."""
    for attempt, delay in enumerate((*delays, None), start=1):
        try:
            message.send(fail_silently=False)
            return True
        except Exception as exc:
            if delay is None or not _is_retryable(exc):
                logger.exception("Failed to send %s email after %d attempts", template, attempt)
                return False
            logger.warning("Sending %s email failed (attempt %d), retrying in %ss", template, attempt, delay)
            time.sleep(delay)
    return False


def send_templated_email(
    to: str,
    subject: str,
    template: str,
    context: Optional[dict] = None,
    tags: Optional[list[str]] = None,
) -> bool:
    """Send one templated email, in the background when EMAIL_SEND_ASYNC is
    on. Returns True once it is sent or queued, False if it could not be
    built or (inline) every attempt failed. Never raises, so a mail problem
    never breaks the request that caused it."""
    try:
        message = _build_message(to, subject, template, context, tags)
    except Exception:
        logger.exception("Failed to render %s email", template)
        return False

    if getattr(settings, "EMAIL_SEND_ASYNC", False):
        try:
            _get_executor().submit(_deliver, message, template)
            return True
        except RuntimeError:
            # The pool is shutting down (process exit): send inline instead.
            pass
    return _deliver(message, template, delays=())
