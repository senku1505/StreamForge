"""Guests are real accounts, one per visitor, without a password."""

import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone

GUEST_PREFIX = "guest-"  # signup does not allow "-", so nobody can claim a guest name


def is_guest(user):
    return user.is_authenticated and user.username.startswith(GUEST_PREFIX)


def create_guest():
    user = User(username=GUEST_PREFIX + secrets.token_hex(5))
    user.set_unusable_password()
    user.save()
    return user


def guest_expiry():
    return timezone.now() + timedelta(hours=settings.GUEST_TTL_HOURS)


def can_view(user, video):
    return (
        video.visibility != video.Visibility.PRIVATE
        or video.owner_id == user.id
        or user.is_staff
    )
