"""
WSGI config for project project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings")

application = get_wsgi_application()

# Build the URL routes (and the whole API they import) now, not on the first
# request. Under gunicorn --preload this runs once before the workers fork,
# so the first request after a deploy is as fast as the rest.
from django.urls import get_resolver  # noqa: E402

get_resolver().url_patterns
