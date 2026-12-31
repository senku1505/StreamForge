import secrets

from django.conf import settings
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone


def new_public_id():
    """11 random characters. Links cannot be guessed by counting, unlike database ids."""
    return secrets.token_urlsafe(8)


class Video(models.Model):
    """One upload. This table is also the job queue: see queue.py."""

    class Visibility(models.TextChoices):
        PUBLIC = "public", "Public"  # listed in the library and searchable
        UNLISTED = "unlisted", "Unlisted"  # anyone with the link
        PRIVATE = "private", "Private"  # only the owner

    class Status(models.TextChoices):
        UPLOADING = "uploading", "Uploading"
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    public_id = models.CharField(max_length=16, unique=True, default=new_public_id, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="videos")
    title = models.CharField(max_length=120)
    visibility = models.CharField(max_length=10, choices=Visibility, default=Visibility.UNLISTED)

    # Job state
    status = models.CharField(max_length=12, choices=Status, default=Status.UPLOADING)
    stage = models.CharField(max_length=20, blank=True)
    progress = models.PositiveSmallIntegerField(default=0)
    attempts = models.PositiveSmallIntegerField(default=0)
    run_after = models.DateTimeField(default=timezone.now)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)

    # Files and results
    source_key = models.CharField(max_length=200, blank=True)
    size_bytes = models.BigIntegerField(default=0)  # everything stored for this video
    duration = models.FloatField(null=True, blank=True)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    captions = models.TextField(blank=True)  # WebVTT
    transcript = models.TextField(blank=True)  # the same words as plain text, for search
    language = models.CharField(max_length=10, blank=True)

    views = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status", "run_after"])]

    def __str__(self):
        return self.title

    @property
    def playable(self):
        """Watchable. True before `done`, once the smallest quality is published."""
        return self.status == self.Status.DONE or self.duration is not None

    @property
    def prefix(self):
        return f"videos/{self.public_id}/"


class Rendition(models.Model):
    """One quality level of a finished video, e.g. 720p."""

    video = models.ForeignKey(Video, models.CASCADE, related_name="renditions")
    name = models.CharField(max_length=10)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    bandwidth = models.PositiveIntegerField()  # peak bits per second
    playlist = models.TextField()  # HLS media playlist with plain file names

    class Meta:
        ordering = ["-bandwidth"]
        constraints = [models.UniqueConstraint(fields=["video", "name"], name="one_per_quality")]


class RateEvent(models.Model):
    """One counted action, for rate limits that work across server instances."""

    key = models.CharField(max_length=80, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


@receiver(post_delete, sender=Video)
def delete_files(sender, instance, **kwargs):
    """Runs for every delete, including cascades from deleting a user."""
    from . import storage

    def remove():
        storage.delete_prefix(instance.prefix)
        if instance.source_key:
            storage.delete(instance.source_key)

    # Only after the row is really gone, and never fail the request over it.
    transaction.on_commit(remove, robust=True)
