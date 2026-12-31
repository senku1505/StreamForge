"""A job queue inside Postgres.

A worker claims a row with SELECT ... FOR UPDATE SKIP LOCKED, so two workers never
get the same job and neither waits for the other. While working it updates
`heartbeat_at`. If the heartbeat stops, the job is taken over.

Every write after claiming also checks `attempts`. If the video was deleted or
taken over, the write matches nothing and the old worker stops.
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Video

Status = Video.Status


class LostClaim(Exception):
    """This job is no longer ours."""


def claim():
    """Take the next job that is due, or return None."""
    while True:
        now = timezone.now()
        stale = now - timedelta(seconds=settings.JOB_STALE_SECONDS)
        with transaction.atomic():
            video = (
                Video.objects.select_for_update(skip_locked=True)
                .filter(
                    Q(status=Status.QUEUED, run_after__lte=now)
                    | Q(status=Status.PROCESSING, heartbeat_at__lt=stale)
                )
                .order_by("run_after", "id")
                .first()
            )
            if video is None:
                return None
            if video.attempts >= settings.JOB_MAX_ATTEMPTS:  # it keeps killing the worker
                video.status, video.error = Status.FAILED, "Processing stopped too many times."
                video.save(update_fields=["status", "error"])
                continue
            video.status, video.stage, video.progress = Status.PROCESSING, "starting", 0
            video.attempts += 1
            video.heartbeat_at = now
            video.save(update_fields=["status", "stage", "progress", "attempts", "heartbeat_at"])
            return video


def update(video, **fields):
    """Write to a job we hold. Raises LostClaim if we no longer hold it."""
    fields.setdefault("heartbeat_at", timezone.now())
    changed = Video.objects.filter(
        pk=video.pk, status=Status.PROCESSING, attempts=video.attempts
    ).update(**fields)
    if not changed:
        raise LostClaim(video.public_id)


def fail(video, message, permanent=False):
    """Queue another try after a short wait, or give up."""
    fields = {"error": message[:300], "stage": "", "progress": 0}
    if permanent or video.attempts >= settings.JOB_MAX_ATTEMPTS:
        fields["status"] = Status.FAILED
        if permanent:
            fields.update(source_key="", size_bytes=0)
    else:
        fields["status"] = Status.QUEUED
        fields["run_after"] = timezone.now() + timedelta(seconds=30 * video.attempts)
    update(video, **fields)


def retry(video):
    """The owner's "try again" button. Only for failures that could succeed."""
    return Video.objects.filter(pk=video.pk, status=Status.FAILED).exclude(source_key="").update(
        status=Status.QUEUED, attempts=0, error="", progress=0, run_after=timezone.now()
    )


def seconds_until_next():
    """How long an idle worker may sleep before a job could become due."""
    now = timezone.now()
    wait = settings.WORKER_IDLE_SECONDS
    queued = Video.objects.filter(status=Status.QUEUED).order_by("run_after").first()
    if queued:
        wait = min(wait, (queued.run_after - now).total_seconds())
    running = Video.objects.filter(status=Status.PROCESSING).order_by("heartbeat_at").first()
    if running and running.heartbeat_at:
        due = running.heartbeat_at + timedelta(seconds=settings.JOB_STALE_SECONDS)
        wait = min(wait, (due - now).total_seconds())
    return max(1, wait)
