"""Tests for moving a raw-recording transcript onto the edited video with cuts.json.
Run: python -m unittest discover -s test -v"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))

from common import cuts, ffmpeg, locate  # noqa: E402
from common.transcript import Sentence, Word, load_sentences  # noqa: E402

FPS = [25, 1]  # easy numbers: 25 frames = 1 s


def write_cuts(path: Path, keep: list[list[int]]) -> Path:
    path.write_text(json.dumps({"fps": FPS, "keep_frames": keep}), encoding="utf-8")
    return path


class MapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cuts test ")
        # keep raw 0-2 s and 5-8 s: edited video = 0-2 s, then raw 5 s at edited 2 s
        self.pieces = cuts.load_pieces(write_cuts(Path(self.tmp.name) / "cuts.json",
                                                  [[0, 50], [125, 200]]))

    def tearDown(self):
        self.tmp.cleanup()

    def test_pieces_and_times(self):
        self.assertEqual([(p.raw_start, p.raw_end, p.edit_start) for p in self.pieces],
                         [(0.0, 2.0, 0.0), (5.0, 8.0, 2.0)])
        self.assertEqual(cuts.map_time(1.0, self.pieces), 1.0)
        self.assertEqual(cuts.map_time(6.5, self.pieces), 3.5)
        self.assertIsNone(cuts.map_time(3.0, self.pieces))   # cut out
        self.assertIsNone(cuts.map_time(9.0, self.pieces))   # after the end

    def test_words_in_cut_parts_are_dropped(self):
        words = [Word("ሀ", 0.5, 0.9), Word("retake", 3.0, 3.4), Word("ለ", 6.0, 6.4)]
        kept, dropped = cuts.map_words(words, self.pieces)
        self.assertEqual(dropped, 1)
        self.assertEqual([(w.text, w.start, w.end) for w in kept], [("ሀ", 0.5, 0.9), ("ለ", 3.0, 3.4)])

    def test_word_across_a_cut_is_clamped(self):
        kept, _ = cuts.map_words([Word("ሐ", 1.9, 2.05)], self.pieces)  # middle 1.975 survives
        self.assertEqual(len(kept), 1)
        self.assertLessEqual(kept[0].end, 2.0 + 0.05)
        self.assertGreater(kept[0].end, kept[0].start)

    def test_sentences_renumbered_and_empty_ones_vanish(self):
        s1 = Sentence(1, 0.5, 0.9, "ሀ", [Word("ሀ", 0.5, 0.9)])
        s2 = Sentence(2, 3.0, 3.4, "retake", [Word("retake", 3.0, 3.4)])
        s3 = Sentence(3, 6.0, 6.4, "ለ", [Word("ለ", 6.0, 6.4)])
        out, dropped = cuts.map_sentences([s1, s2, s3], self.pieces)
        self.assertEqual([(s.index, s.text, s.start) for s in out], [(1, "ሀ", 0.5), (2, "ለ", 3.0)])
        self.assertEqual(dropped, 1)


@unittest.skipUnless(ffmpeg.which("ffmpeg"), "ffmpeg missing")
class LocateTests(unittest.TestCase):
    def test_raw_transcript_with_cuts_is_mapped(self):
        with tempfile.TemporaryDirectory(prefix="cuts locate ") as tmp:
            folder = Path(tmp) / "My Video (Ep 7)"
            folder.mkdir()
            # 4 s edited video, transcript of a 10 s raw recording
            ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=300:duration=4", "-f", "lavfi",
                        "-i", "color=c=black:s=320x240:d=4", "-shortest", folder / "edited.mp4"])
            words = [{"text": t, "start": s, "end": s + 0.4, "type": "word"}
                     for t, s in (("ሀ።", 0.2), ("cut", 4.0), ("ለ።", 8.2))]
            (folder / "raw transcript.json").write_text(json.dumps({"words": words}), encoding="utf-8")
            write_cuts(folder / "cuts.json", [[0, 50], [200, 250]])  # keep 0-2 s and 8-10 s

            res = locate.locate(folder)
            self.assertEqual(res["status"], "ok", res)
            self.assertTrue(res["cuts"].endswith("cuts.json"))
            self.assertEqual(res["warnings"], [])
            stored = json.loads((folder / "studio.json").read_text(encoding="utf-8"))
            self.assertEqual(stored["inputs"]["cuts"], "cuts.json")
            # second run reuses studio.json and still knows the cuts file
            self.assertIn("cuts", locate.locate(folder))

            sentences = load_sentences(res["transcript"], cuts_path=res["cuts"])
            self.assertEqual([(s.text, s.start) for s in sentences], [("ሀ።", 0.2), ("ለ።", 2.2)])


if __name__ == "__main__":
    unittest.main()
