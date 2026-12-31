from videos import storage
from videos.models import Rendition, Video

from .base import Base


class AccessTests(Base):
    def setUp(self):
        super().setUp()
        self.owner, self.stranger = self.user("owner"), self.user("stranger")

    def finished(self, visibility, **fields):
        video = self.video(self.owner, visibility=visibility, **fields)
        Rendition.objects.create(
            video=video, name="720p", width=1280, height=720, bandwidth=100,
            playlist="#EXTM3U\n#EXTINF:6.0,\nseg000.ts\n#EXT-X-ENDLIST\n",
        )
        return video

    def urls(self, video):
        i = video.public_id
        return [f"/w/{i}/", f"/api/videos/{i}/", f"/v/{i}/master.m3u8", f"/v/{i}/720p.m3u8",
                f"/v/{i}/captions.vtt"]

    def test_private_videos_are_hidden_from_everyone_else(self):
        video = self.finished("private", captions="WEBVTT\n")
        for url in self.urls(video):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.client.force_login(self.stranger)
        for url in self.urls(video):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.client.force_login(self.owner)
        for url in self.urls(video):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_unlisted_works_by_link_but_is_not_listed(self):
        video = self.finished("unlisted")
        self.assertEqual(self.client.get(f"/w/{video.public_id}/").status_code, 200)
        self.assertEqual(self.client.get("/api/videos/").json()["videos"], [])

    def test_search_finds_titles_and_spoken_words(self):
        self.finished("public", title="Sunset", transcript="the monsoon has arrived")
        self.finished("public", title="Cooking")
        self.finished("private", title="Sunset secrets")

        def titles(q):
            return [v["title"] for v in self.client.get("/api/videos/", {"q": q}).json()["videos"]]

        self.assertEqual(titles("sunset"), ["Sunset"])
        self.assertEqual(titles("MONSOON"), ["Sunset"])
        self.assertEqual(len(titles("")), 2)

    def test_playlist_has_signed_segment_links(self):
        video = self.finished("public")
        body = self.client.get(f"/v/{video.public_id}/720p.m3u8").content.decode()
        self.assertIn(f"{video.prefix}720p/seg000.ts?", body)
        self.assertIn("X-Amz-Signature=", body)

    def test_only_the_owner_can_edit_and_only_title_and_visibility(self):
        video = self.finished("public")
        url = f"/api/videos/{video.public_id}/"
        self.client.force_login(self.stranger)
        response = self.client.patch(url, {"title": "Mine now"}, content_type="application/json")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)

        self.client.force_login(self.owner)
        response = self.client.patch(
            url,
            {"title": "New", "status": "failed", "owner": self.stranger.id, "views": 999},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        video.refresh_from_db()
        self.assertEqual((video.title, video.status, video.owner, video.views),
                         ("New", "done", self.owner, 0))

    def test_guests_cannot_publish(self):
        self.client.post("/api/guest/")
        from videos.models import Video
        from django.contrib.auth.models import User

        guest = User.objects.get(username__startswith="guest-")
        video = self.video(guest)
        response = self.client.patch(
            f"/api/videos/{video.public_id}/", {"visibility": "public"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_deleting_removes_the_files(self):
        video = self.finished("public")
        self.put(video.prefix + "720p/seg000.ts")
        self.client.force_login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f"/api/videos/{video.public_id}/").status_code, 204)
        self.assertIsNone(storage.size(video.prefix + "720p/seg000.ts"))
        self.assertFalse(Video.objects.exists())

    def test_views_count_once_per_visitor_and_not_for_the_owner(self):
        video = self.finished("public")
        url = f"/api/videos/{video.public_id}/view/"
        self.client.post(url)
        self.client.post(url)
        self.client.force_login(self.owner)
        self.client.post(url, REMOTE_ADDR="10.0.0.9")
        video.refresh_from_db()
        self.assertEqual(video.views, 1)

    def test_counting_a_view_does_not_reveal_a_private_video(self):
        video = self.video(self.owner, visibility="private")
        response = self.client.post(f"/api/videos/{video.public_id}/view/")
        self.assertEqual(response.status_code, 404)

    def test_titles_are_never_treated_as_html(self):
        video = self.finished("public", title='<script>alert("x")</script>')
        page = self.client.get(f"/w/{video.public_id}/").content.decode()
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;", page)

    def test_pages_send_a_content_security_policy(self):
        policy = self.client.get("/")["Content-Security-Policy"]
        self.assertIn("script-src 'self';", policy)
