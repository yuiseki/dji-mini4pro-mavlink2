import io
import pathlib
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

import pytest

pytest.importorskip("av")
from PIL import Image  # noqa: E402

sys.path[:0] = [str(pathlib.Path(__file__).parents[1] / "hub"), str(pathlib.Path(__file__).parent)]
import recording  # noqa: E402
from fake_phone import FakePhone  # noqa: E402
from hub import Hub  # noqa: E402

SIZE = (64, 36)  # of the fake phone's one picture


class VideoTest(unittest.TestCase):
    def start(self, h264=True, garble=False, record=None):
        self.phone = FakePhone("tok")
        self.phone.h264, self.phone.garble = h264, garble
        self.hub = Hub("127.0.0.1", "tok", self.phone.port, 0, 0, record).start()
        self.addCleanup(self.phone.close)
        self.addCleanup(self.hub.close)

    def until(self, test, seconds=6):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)

    def picture(self):
        self.until(lambda: self.hub.jpeg)
        self.hub.jpeg = None
        self.until(lambda: self.hub.jpeg)
        return Image.open(io.BytesIO(self.hub.jpeg))

    def test_pictures_of_a_video_arrive_as_jpegs_with_their_time(self):
        self.start()
        self.until(lambda: self.phone.wish == (1920, 2500))
        self.assertEqual(self.picture().size, SIZE)
        self.until(lambda: self.hub.delay is not None)  # after the first ping
        self.assertLess(self.hub.delay, 150)
        self.assertGreater(self.hub.view({})["fps"], 10)

    def test_a_recording_keeps_the_small_original_and_reads_as_jpegs(self):
        with tempfile.TemporaryDirectory() as d:
            self.start(record=pathlib.Path(d))
            self.picture()
            self.hub.record(True)
            time.sleep(1.5)
            tape = self.hub.tape.path
            self.hub.record(False)
            self.assertEqual((tape / "video.mjpeg").stat().st_size, 0)
            got = [body for kind, *_, body in recording.read(tape) if kind == "J"]
            self.assertGreater(len(got), 10)
            self.assertEqual(Image.open(io.BytesIO(got[0])).size, SIZE)

    def test_the_words_of_the_aircraft(self):
        self.assertEqual(Hub._health("[0x1 NOTICE a, b: c, 0x2 WARNING d]"), ["0x1 NOTICE a, b: c", "0x2 WARNING d"])
        self.assertEqual(Hub._health(None), [])

    def test_an_app_without_video_is_not_asked(self):
        self.start(h264=False)
        self.picture()
        self.assertIsNone(self.phone.wish)

    def test_goes_back_to_jpeg_when_nothing_comes_out(self):
        self.start(garble=True)
        self.until(lambda: self.phone.wish)
        self.picture()
        self.assertIsNone(self.phone.wish)

    def test_changes_when_asked_from_this_computer(self):
        self.start()
        self.picture()
        def post(path):
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.hub.page_port}{path}", method="POST"), timeout=3)
        post("/video/1280/6000")
        self.until(lambda: self.phone.wish == (1280, 6000))
        self.picture()
        post("/video/jpeg")
        self.until(lambda: self.phone.wish is None)
        self.picture()
        with self.assertRaises(urllib.error.HTTPError):
            post("/video/1/2/3")


if __name__ == "__main__":
    unittest.main()
