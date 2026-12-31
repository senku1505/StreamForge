"""The real FFmpeg pipeline on a small generated video."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from django.test import override_settings

from videos import media, storage
from videos.management.commands.worker import run_one
from videos.models import Video

from .base import Base


def make_video(path, size="1280x720", seconds=14):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y",
         "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30:duration={seconds}",
         "-f", "lavfi", "-i", f"sine=duration={seconds}",
         "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(path)],
        check=True,
    )


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class TranscodeTests(Base):
    def setUp(self):
        super().setUp()
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        captions = patch("videos.captions.transcribe", return_value=([(0, 2, "hello there")], "en"))
        available = patch("videos.captions.available", return_value=True)
        self.transcribe = captions.start()
        available.start()
        self.addCleanup(patch.stopall)

    def job(self, path):
        video = self.video(self.user(), status="queued", source_key="sources/x.mp4")
        storage.upload(path, video.source_key, "video/mp4")
        return video

    def test_a_video_becomes_streams_images_and_captions(self):
        source = self.folder / "in.mp4"
        make_video(source)
        video = self.job(source)
        self.assertTrue(run_one())
        video.refresh_from_db()
        self.assertEqual((video.status, video.progress, video.error), ("done", 100, ""))
        self.assertEqual((video.width, video.height), (1280, 720))
        self.assertEqual(video.transcript, "hello there")

        renditions = list(video.renditions.all())
        self.assertEqual([r.name for r in renditions], ["720p", "480p"])
        for rendition in renditions:
            lengths = [round(s) for s, _ in media.segments(rendition.playlist)]
            self.assertEqual(lengths, [6, 6, 2], rendition.name)
            for _, file in media.segments(rendition.playlist):
                self.assertTrue(storage.size(f"{video.prefix}{rendition.name}/{file}"))
        self.assertTrue(storage.size(video.prefix + "thumb.jpg"))
        self.assertTrue(storage.size(video.prefix + "sprite.jpg"))
        self.assertIsNone(storage.size("sources/x.mp4"))  # the upload is not kept
        self.assertGreater(video.size_bytes, 0)

    def test_captions_failing_does_not_fail_the_video(self):
        self.transcribe.side_effect = RuntimeError("model broke")
        source = self.folder / "in.mp4"
        make_video(source, size="320x240", seconds=2)
        video = self.job(source)
        with self.assertLogs("videos", "ERROR"):
            run_one()
        video.refresh_from_db()
        self.assertEqual((video.status, video.captions), ("done", ""))

    def test_a_playlist_dressed_up_as_a_video_is_refused(self):
        """Without the format whitelist FFmpeg would follow it to other files."""
        secret = self.folder / "secret.ts"
        make_video(self.folder / "real.mp4", size="320x240", seconds=2)
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.folder / "real.mp4"),
                        "-c", "copy", str(secret)], check=True)
        trick = self.folder / "trick.mp4"
        trick.write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\n{secret}\n#EXT-X-ENDLIST\n")
        video = self.job(trick)
        run_one()
        video.refresh_from_db()
        self.assertEqual(video.status, "failed")
        self.assertIn("not a video file", video.error)
        self.assertIsNone(storage.size("sources/x.mp4"))

    @override_settings(STORAGE_CAP_BYTES=1000)
    def test_no_room_for_the_streams(self):
        source = self.folder / "in.mp4"
        make_video(source, seconds=2)
        video = self.job(source)
        run_one()
        video.refresh_from_db()
        self.assertEqual(video.status, "failed")
        self.assertIn("storage", video.error)

    def test_the_smallest_quality_can_be_watched_while_the_rest_is_made(self):
        source = self.folder / "in.mp4"
        make_video(source, seconds=2)
        video = self.job(source)
        real = media.transcode_command
        calls = []

        def second_run_breaks(*args):
            calls.append(args)
            return real(*args) if len(calls) == 1 else ["false"]

        with patch("videos.media.transcode_command", side_effect=second_run_breaks):
            run_one()
        video.refresh_from_db()
        self.assertEqual((video.status, video.playable), ("queued", True))
        self.assertEqual([r.name for r in video.renditions.all()], ["480p"])
        self.client.force_login(video.owner)
        self.assertContains(self.client.get(f"/v/{video.public_id}/master.m3u8"), "480p.m3u8")

        Video.objects.filter(pk=video.pk).update(run_after=video.created_at)  # skip the wait
        run_one()
        video.refresh_from_db()
        self.assertEqual(video.status, "done")
        self.assertEqual([r.name for r in video.renditions.all()], ["720p", "480p"])

    def test_nothing_to_do(self):
        self.assertFalse(run_one())
        self.assertFalse(Video.objects.exists())
