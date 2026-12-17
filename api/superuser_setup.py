import os
import django
from decouple import config

# Set up Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings")
django.setup()

from django.contrib.auth import get_user_model

User = get_user_model()

USERNAME = config("DJANGO_SUPERUSER_USERNAME")
EMAIL = config("DJANGO_SUPERUSER_EMAIL")
PASSWORD = config("DJANGO_SUPERUSER_PASSWORD")

# The user model logs in by email (USERNAME is only stored as the first
# name), so check by email: checking by username never matched, and every
# restart after the first crashed on the duplicate email.
if not User.objects.filter(email__iexact=EMAIL).exists():
    User.objects.create_superuser(email=EMAIL, password=PASSWORD, first_name=USERNAME)
    print("✅ Superuser '{}' created.".format(EMAIL))
else:
    print("ℹ️ Superuser '{}' already exists. Skipping.".format(EMAIL))
