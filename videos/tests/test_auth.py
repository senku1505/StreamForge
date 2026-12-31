from django.contrib.auth.models import User
from django.test import Client

from videos import cleanup
from videos.models import Video

from .base import Base


class AccountTests(Base):
    def post(self, url, data=None, client=None):
        return (client or self.client).post(url, data or {}, content_type="application/json")

    def test_sign_up_then_log_in(self):
        response = self.post("/api/signup/", {"username": "alice", "password": "correct-horse-9"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.get("/api/videos/mine/").status_code, 200)
        self.post("/api/logout/")
        self.assertEqual(self.client.get("/api/videos/mine/").status_code, 403)
        ok = self.post("/api/login/", {"username": "alice", "password": "correct-horse-9"})
        self.assertEqual(ok.status_code, 200)

    def test_wrong_password(self):
        self.user()
        response = self.post("/api/login/", {"username": "alice", "password": "nope"})
        self.assertEqual(response.status_code, 401)

    def test_weak_password_is_refused(self):
        response = self.post("/api/signup/", {"username": "alice", "password": "password"})
        self.assertEqual(response.status_code, 400)

    def test_username_is_unique_ignoring_case(self):
        self.user("alice")
        response = self.post("/api/signup/", {"username": "Alice", "password": "correct-horse-9"})
        self.assertEqual(response.status_code, 400)

    def test_guest_names_cannot_be_registered(self):
        response = self.post("/api/signup/", {"username": "guest-abc", "password": "correct-horse-9"})
        self.assertEqual(response.status_code, 400)

    def test_every_guest_gets_their_own_account(self):
        other = Client()
        first = self.post("/api/guest/").json()["username"]
        second = self.post("/api/guest/", client=other).json()["username"]
        self.assertNotEqual(first, second)
        self.assertFalse(User.objects.get(username=first).has_usable_password())

    def test_one_guest_cannot_delete_another_guests_video(self):
        first = self.post("/api/guest/").json()["username"]
        video = self.video(User.objects.get(username=first))
        other = Client()
        self.post("/api/guest/", client=other)
        self.assertEqual(other.delete(f"/api/videos/{video.public_id}/").status_code, 404)
        self.assertTrue(Video.objects.filter(pk=video.pk).exists())

    def test_guest_creation_is_rate_limited(self):
        codes = [self.post("/api/guest/", client=Client()).status_code for _ in range(6)]
        self.assertEqual(codes, [201] * 5 + [429])

    def test_login_and_signup_need_the_csrf_token(self):
        strict = Client(enforce_csrf_checks=True)
        for url in ("/api/guest/", "/api/login/", "/api/signup/"):
            self.assertEqual(self.post(url, client=strict).status_code, 403, url)
        strict.get("/login/")
        token = strict.cookies["csrftoken"].value
        response = strict.post("/api/guest/", headers={"X-CSRFToken": token})
        self.assertEqual(response.status_code, 201)

    def test_logged_in_writes_need_the_csrf_token(self):
        video = self.video(self.user())
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(video.owner)
        self.assertEqual(strict.delete(f"/api/videos/{video.public_id}/").status_code, 403)

    def test_cleanup_removes_expired_guest_videos(self):
        from django.utils import timezone

        video = self.video(self.user(), expires_at=timezone.now())
        self.put(video.prefix + "thumb.jpg")
        with self.captureOnCommitCallbacks(execute=True):
            cleanup.run()
        self.assertFalse(Video.objects.exists())
