from unittest.mock import patch

from django.test import override_settings

from videos import storage
from videos.models import Video

from .base import Base


class UploadTests(Base):
    def setUp(self):
        super().setUp()
        self.owner = self.user()
        self.client.force_login(self.owner)

    def start(self, **fields):
        data = {"title": "Clip", "filename": "clip.mp4", "size": 5, **fields}
        return self.client.post("/api/videos/", data, content_type="application/json")

    def confirm(self, public_id):
        return self.client.post(f"/api/videos/{public_id}/uploaded/")

    def test_upload_then_confirm_queues_the_job_and_wakes_the_worker(self):
        response = self.start()
        self.assertEqual(response.status_code, 201)
        video = Video.objects.get()
        self.assertEqual(video.status, "uploading")
        self.assertIn(video.source_key, response.json()["upload_url"])
        self.put(video.source_key, b"12345")
        with patch("videos.api.wake_worker") as wake:
            self.assertEqual(self.confirm(video.public_id).json()["status"], "queued")
        wake.assert_called_once()

    def test_confirm_without_a_file(self):
        public_id = self.start().json()["video"]["id"]
        self.assertEqual(self.confirm(public_id).status_code, 400)

    def test_a_file_of_the_wrong_size_is_thrown_away(self):
        public_id = self.start().json()["video"]["id"]
        video = Video.objects.get()
        self.put(video.source_key, b"123456789")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.confirm(public_id).status_code, 400)
        self.assertFalse(Video.objects.exists())
        self.assertIsNone(storage.size(video.source_key))

    def test_must_be_signed_in(self):
        self.client.logout()
        self.assertEqual(self.start().status_code, 403)

    def test_only_video_extensions(self):
        self.assertEqual(self.start(filename="notes.txt").status_code, 400)

    @override_settings(MAX_UPLOAD_BYTES=4)
    def test_size_limit(self):
        self.assertEqual(self.start().status_code, 400)

    @override_settings(VIDEOS_PER_USER=1)
    def test_videos_per_user(self):
        self.assertEqual(self.start().status_code, 201)
        self.assertEqual(self.start().status_code, 400)

    @override_settings(STORAGE_CAP_BYTES=8)
    def test_total_storage_cap(self):
        self.assertEqual(self.start().status_code, 201)
        self.assertEqual(self.start().status_code, 400)

    def test_guest_uploads_expire(self):
        self.client.logout()
        self.client.post("/api/guest/")
        self.assertEqual(self.start().status_code, 201)
        self.assertIsNotNone(Video.objects.get().expires_at)

    def test_another_user_cannot_confirm(self):
        public_id = self.start().json()["video"]["id"]
        self.client.force_login(self.user("bob"))
        self.assertEqual(self.confirm(public_id).status_code, 404)
