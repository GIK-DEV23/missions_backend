"""Templated transactional email.

Every email has an HTML and a plain-text template under templates/emails/
(<name>.html and <name>.txt), both rendered from the same context. Sending
goes through Django's mail API, so the backend (Resend in production, the
console locally, memory in tests) comes from settings.EMAIL_BACKEND.
"""
import logging
from typing import Optional
from urllib.parse import urlparse

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils import timezone

logger = logging.getLogger(__name__)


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


def send_templated_email(
    to: str,
    subject: str,
    template: str,
    context: Optional[dict] = None,
    tags: Optional[list[str]] = None,
) -> bool:
    """Send one templated email. Returns False (and logs) on failure rather
    than raising, so a mail outage never breaks the request that caused it."""
    try:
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
        message.send(fail_silently=False)
        return True
    except Exception:
        logger.exception("Failed to send %s email", template)
        return False
