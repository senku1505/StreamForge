from django.test import SimpleTestCase

from videos import media


def names(width, height):
    return [(q.name, q.width, q.height) for q in media.plan_qualities(width, height)]


def probe(**video):
    stream = {"codec_type": "video", "width": 1920, "height": 1080, **video}
    return {"format": {"duration": "10.0"}, "streams": [stream]}


class MediaTests(SimpleTestCase):
    def test_qualities_never_upscale(self):
        self.assertEqual(names(1920, 1080),
                         [("1080p", 1920, 1080), ("720p", 1280, 720), ("480p", 854, 480)])
        self.assertEqual(names(3840, 2160)[0], ("1080p", 1920, 1080))
        self.assertEqual(names(1280, 720), [("720p", 1280, 720), ("480p", 854, 480)])
        self.assertEqual(names(640, 360), [("360p", 640, 360)])
        self.assertEqual(names(333, 201), [("200p", 332, 200)])

    def test_portrait_keeps_its_shape(self):
        self.assertEqual(names(1080, 1920)[0], ("1080p", 1080, 1920))

    def test_phone_rotation_swaps_the_sides(self):
        info = media.parse_probe(probe(side_data_list=[{"rotation": -90}]))
        self.assertEqual((info.width, info.height), (1080, 1920))

    def test_non_square_pixels(self):
        info = media.parse_probe(probe(width=1440, sample_aspect_ratio="4:3"))
        self.assertEqual(info.width, 1920)

    def test_audio_only_is_refused(self):
        with self.assertRaises(media.BadVideo):
            media.parse_probe({"format": {"duration": "3"}, "streams": [{"codec_type": "audio"}]})

    def test_cover_art_is_not_a_video(self):
        with self.assertRaises(media.BadVideo):
            media.parse_probe(probe(disposition={"attached_pic": 1}))

    def test_captions_escape_markup_and_timing_arrows(self):
        vtt, text = media.webvtt([(0, 1.5, " a <b> --> c "), (2, 2, "empty"), (3, 4, "  ")])
        self.assertIn("00:00:00.000 --> 00:00:01.500\na &lt;b&gt; --&gt; c", vtt)
        self.assertEqual(vtt.count("-->"), 1)
        self.assertEqual(text, "a <b> --> c")

    def test_no_speech_means_no_captions(self):
        self.assertEqual(media.webvtt([]), ("", ""))

    def test_segments_are_replaced_by_signed_links(self):
        playlist = "#EXTM3U\n#EXTINF:6.0,\nseg000.ts\n"
        self.assertEqual(media.segments(playlist), [(6.0, "seg000.ts")])
        self.assertIn("https://x/seg000.ts", media.signed_playlist(playlist, "https://x/{}".format))
