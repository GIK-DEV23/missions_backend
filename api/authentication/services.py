import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone

from authentication.models import PasswordResetToken
from base.emails import send_templated_email
from base.utils.exceptions import CustomValidationError, handle_cleaning_error
from users.models import User

RESET_TOKEN_TTL_MINUTES = 30


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode()).hexdigest()


# No 0/O, 1/l/I: the password is read off an email and typed by hand.
_PASSWORD_ALPHABETS = (
    "ABCDEFGHJKLMNPQRSTUVWXYZ",
    "abcdefghijkmnopqrstuvwxyz",
    "23456789",
)
GENERATED_PASSWORD_LENGTH = 12


def generate_password(length: int = GENERATED_PASSWORD_LENGTH) -> str:
    """A random password with at least one upper, lower and digit that
    passes AUTH_PASSWORD_VALIDATORS."""
    alphabet = "".join(_PASSWORD_ALPHABETS)
    rng = secrets.SystemRandom()
    while True:
        chars = [secrets.choice(a) for a in _PASSWORD_ALPHABETS]
        chars += [secrets.choice(alphabet) for _ in range(length - len(chars))]
        rng.shuffle(chars)
        password = "".join(chars)
        try:
            validate_password(password)
            return password
        except DjangoValidationError:
            continue


def send_account_created_email(user: User, password: str, created_by: User = None) -> bool:
    creator = None
    if created_by is not None:
        creator = created_by.get_full_name().strip() or None
    return send_templated_email(
        to=user.email,
        subject="Your GIK Missions account: temporary password",
        template="account_created",
        context={
            "first_name": user.first_name,
            "email": user.email,
            "password": password,
            "created_by": creator,
        },
    )


def _send_reset_email(user: User, raw_token: str) -> None:
    send_templated_email(
        to=user.email,
        subject="Reset your GIK Missions password",
        template="password_reset",
        context={
            "first_name": user.first_name,
            "email": user.email,
            "reset_url": "{}?token={}".format(settings.PASSWORD_RESET_URL_BASE, raw_token),
            "ttl_minutes": RESET_TOKEN_TTL_MINUTES,
        },
    )


def send_password_changed_email(user: User) -> None:
    send_templated_email(
        to=user.email,
        subject="Your GIK Missions password was changed",
        template="password_changed",
        context={
            "first_name": user.first_name,
            "email": user.email,
            "changed_at": timezone.localtime(),
        },
    )


def request_password_reset(email: str) -> None:
    """Always behaves identically whether or not the email exists — the
    caller (the API view) always returns success either way."""
    user = User.objects.filter(email__iexact=email, is_active=True).first()
    if not user:
        return
    raw_token = secrets.token_urlsafe(32)
    PasswordResetToken.objects.create(
        user=user,
        token_hash=_hash_token(raw_token),
        expires_at=timezone.now() + timedelta(minutes=RESET_TOKEN_TTL_MINUTES),
    )
    _send_reset_email(user, raw_token)


def reset_password(token: str, new_password: str) -> None:
    token_hash = _hash_token(token)
    reset_token = PasswordResetToken.objects.filter(token_hash=token_hash, used_at__isnull=True).first()
    if not reset_token or not reset_token.is_valid:
        raise CustomValidationError("Invalid or expired token")

    user = reset_token.user
    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as e:
        raise CustomValidationError(handle_cleaning_error(e))

    user.set_password(new_password)
    user.save(update_fields=["password"])

    now = timezone.now()
    reset_token.used_at = now
    reset_token.save(update_fields=["used_at"])

    # A successful reset retires every other outstanding link for this user.
    PasswordResetToken.objects.filter(
        user=user, used_at__isnull=True
    ).exclude(id=reset_token.id).update(used_at=now)

    send_password_changed_email(user)


def change_password(user: User, current_password: str, new_password: str) -> None:
    if not user.has_usable_password() or not user.check_password(current_password):
        raise CustomValidationError("Current password is incorrect")
    if current_password == new_password:
        raise CustomValidationError("New password must be different from the current one")
    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as e:
        raise CustomValidationError(handle_cleaning_error(e))

    user.set_password(new_password)
    user.save(update_fields=["password"])
    # Any reset link still outstanding is for the old password: retire it.
    PasswordResetToken.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())
    send_password_changed_email(user)
