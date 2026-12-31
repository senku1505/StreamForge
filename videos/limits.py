"""Rate limits and storage quotas. Counted in the database, because serverless
functions do not share memory."""

import hashlib
from datetime import timedelta

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from .models import RateEvent, Video
from .users import is_guest


def client_ip(request):
    # Vercel sets x-real-ip itself and overwrites anything a visitor sends.
    return request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR", "")


def visitor(request):
    """A stand-in for the address, so raw IPs are not stored."""
    return hashlib.sha256(f"{settings.SECRET_KEY}{client_ip(request)}".encode()).hexdigest()[:16]


def allow(key, limit, seconds):
    """True, and counted, if `key` happened fewer than `limit` times in `seconds`."""
    since = timezone.now() - timedelta(seconds=seconds)
    if RateEvent.objects.filter(key=key, created_at__gte=since).count() >= limit:
        return False
    RateEvent.objects.create(key=key)
    return True


def upload_problem(user, size):
    """Why this upload is not allowed, or None."""
    if size > settings.MAX_UPLOAD_BYTES:
        return f"Files can be at most {settings.MAX_UPLOAD_BYTES // 1024 // 1024} MB."
    allowed = settings.VIDEOS_PER_GUEST if is_guest(user) else settings.VIDEOS_PER_USER
    if Video.objects.filter(owner=user).count() >= allowed:
        return f"You can keep {allowed} videos. Delete one to upload another."
    used = Video.objects.aggregate(total=Sum("size_bytes"))["total"] or 0
    if used + size > settings.STORAGE_CAP_BYTES:
        return "The free storage for this demo is full. Please try again later."
    return None
