"""Housekeeping the worker does, so free storage never fills with leftovers."""

import logging
import time
from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone

from . import storage
from .models import RateEvent, Video

log = logging.getLogger(__name__)
_last_run = 0.0


def run():
    now = timezone.now()
    # Guest videos past their time, and uploads that never finished.
    Video.objects.filter(expires_at__lt=now).delete()
    Video.objects.filter(
        status=Video.Status.UPLOADING, created_at__lt=now - timedelta(hours=2)
    ).delete()
    # Guest accounts with nothing left in them.
    User.objects.filter(
        username__startswith="guest-", videos__isnull=True, date_joined__lt=now - timedelta(days=3)
    ).delete()
    RateEvent.objects.filter(created_at__lt=now - timedelta(days=1)).delete()


def run_if_due(every=3600):
    global _last_run
    if time.monotonic() - _last_run >= every or not _last_run:
        _last_run = time.monotonic()
        try:
            run()
        except Exception:
            log.exception("cleanup failed")


def remove_orphan(video):
    """A job was deleted while we worked: drop whatever we had already uploaded."""
    if not Video.objects.filter(pk=video.pk).exists():
        storage.delete_prefix(video.prefix)
