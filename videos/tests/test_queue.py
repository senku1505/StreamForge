import threading
import unittest
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from videos import cleanup, queue, storage
from videos.models import Video

from .base import Base


class QueueTests(Base):
    def queued(self, **fields):
        return self.video(self.user_once(), status="queued", source_key="sources/a.mp4", **fields)

    def user_once(self):
        return User.objects.first() or self.user()

    def age_heartbeat(self, video):
        old = timezone.now() - timedelta(seconds=settings.JOB_STALE_SECONDS + 1)
        Video.objects.filter(pk=video.pk).update(heartbeat_at=old)

    def test_claim_takes_a_job_once(self):
        self.queued()
        job = queue.claim()
        self.assertEqual((job.status, job.attempts), ("processing", 1))
        self.assertIsNone(queue.claim())

    def test_oldest_due_job_first(self):
        later = self.queued(run_after=timezone.now() - timedelta(seconds=1))
        first = self.queued(run_after=timezone.now() - timedelta(seconds=9))
        self.assertEqual(queue.claim().pk, first.pk)
        self.assertEqual(queue.claim().pk, later.pk)

    def test_a_job_waiting_for_retry_is_left_alone(self):
        self.queued(run_after=timezone.now() + timedelta(minutes=5))
        self.assertIsNone(queue.claim())
        self.assertLessEqual(queue.seconds_until_next(), 300)

    def test_a_job_with_no_heartbeat_is_taken_over(self):
        self.queued()
        first = queue.claim()
        self.age_heartbeat(first)
        second = queue.claim()
        self.assertEqual(second.attempts, 2)
        with self.assertRaises(queue.LostClaim):  # the old worker must not write
            queue.update(first, progress=50)

    def test_a_job_that_keeps_dying_is_given_up(self):
        video = self.queued()
        for _ in range(settings.JOB_MAX_ATTEMPTS):
            self.age_heartbeat(queue.claim())
        self.assertIsNone(queue.claim())
        video.refresh_from_db()
        self.assertEqual(video.status, "failed")

    def test_failures_are_retried_then_given_up(self):
        video = self.queued()
        for attempt in range(1, settings.JOB_MAX_ATTEMPTS + 1):
            Video.objects.filter(pk=video.pk).update(run_after=timezone.now())
            queue.fail(queue.claim(), "boom")
            video.refresh_from_db()
            expected = "failed" if attempt == settings.JOB_MAX_ATTEMPTS else "queued"
            self.assertEqual(video.status, expected, attempt)
        self.assertTrue(queue.retry(video))
        video.refresh_from_db()
        self.assertEqual((video.status, video.attempts, video.error), ("queued", 0, ""))

    def test_a_bad_file_is_not_retried(self):
        video = self.queued()
        queue.fail(queue.claim(), "not a video", permanent=True)
        video.refresh_from_db()
        self.assertEqual((video.status, video.source_key, video.size_bytes), ("failed", "", 0))
        self.assertFalse(queue.retry(video))

    def test_deleting_a_video_stops_its_worker(self):
        self.queued()
        job = queue.claim()
        Video.objects.all().delete()
        with self.assertRaises(queue.LostClaim):
            queue.update(job, progress=10)


class CleanupTests(Base):
    def test_a_file_without_a_video_is_removed(self):
        video = self.video(self.user(), status="uploading", source_key="sources/kept.mp4")
        self.put(video.source_key)
        self.put("sources/stray.mp4")
        cleanup.run()
        self.assertEqual(storage.keys("sources/"), ["sources/kept.mp4"])


@unittest.skipUnless(connection.vendor == "postgresql", "needs Postgres row locks")
class SkipLockedTests(TransactionTestCase):
    def test_a_second_worker_skips_a_locked_row(self):
        owner = User.objects.create_user("alice")
        now = timezone.now()
        first, second = (
            Video.objects.create(owner=owner, title=t, status="queued",
                                 run_after=now - timedelta(seconds=s))
            for t, s in (("a", 10), ("b", 5))
        )
        got = []

        def other_worker():
            try:
                got.append(queue.claim())
            finally:
                connections.close_all()

        with transaction.atomic():  # the first worker is in the middle of claiming
            Video.objects.select_for_update().get(pk=first.pk)
            thread = threading.Thread(target=other_worker)
            thread.start()
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive(), "the second worker waited for the lock")
        self.assertEqual(got[0].pk, second.pk)
