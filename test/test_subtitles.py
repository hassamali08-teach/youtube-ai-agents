"""Tests for Agent 3 (Subtitles). Run: python -m unittest discover -s test -v"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "skills" / "subtitles" / "scripts"))

from common import ffmpeg  # noqa: E402
from common.transcript import Word, split_sentences  # noqa: E402
import subtitles as subs  # noqa: E402


def words(spec):
    return [Word(t, s, e) for t, s, e in spec]


class CueTests(unittest.TestCase):
    def test_long_sentence_splits_into_short_cues(self):
        # one 30-word sentence of ~8 characters per word -> several cues
        ws = words([(f"ቃላትቃላት{i}" + ("።" if i == 29 else ""), i * 0.5, i * 0.5 + 0.4) for i in range(30)])
        cues = subs.build_cues(split_sentences(ws))
        self.assertGreater(len(cues), 1)
        for c in cues:
            self.assertLessEqual(len(c.text), subs.LINE_CHARS * subs.MAX_LINES)
            self.assertLessEqual(c.end - c.start, subs.CUE_MAX_SECONDS + subs.TAIL + 0.01)
        self.assertAlmostEqual(sum(c.weight for c in cues), 1.0, places=3)
        for a, b in zip(cues, cues[1:]):
            self.assertLessEqual(a.end, b.start)  # never overlap

    def test_wrap_two_balanced_lines(self):
        lines = subs.wrap_lines("Today we will talk about how to start a small business.")
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(len(x) <= subs.LINE_CHARS for x in lines))

    def test_split_by_weights_keeps_all_words(self):
        text = "one two three four five six seven eight"
        parts = subs.split_by_weights(text, [0.5, 0.5])
        self.assertEqual(" ".join(p for p in parts if p).split(), text.split())
        self.assertTrue(all(parts))

    def test_translated_cues_report_missing(self):
        ws = words([("ሀ።", 0, 1), ("ለ።", 2, 3)])
        cues = subs.build_cues(split_sentences(ws))
        items, missing = subs.translated_cues(cues, {1: "A."})
        self.assertEqual(missing, [2])
        self.assertEqual(items[0][2], "A.")


class RealTranscriptCueTests(unittest.TestCase):
    """Cases found in the client's real transcript (video 1, 2026-11-28)."""

    def test_zero_length_sentence_never_overlaps_next_cue(self):
        from common.transcript import Sentence
        s1 = Sentence(1, 950.3, 952.3, "ኣብ መጽሃይ ክትጽውዕ ይኽእል እዮም ይብሃል",
                      [Word("ኣብ", 950.3, 950.6), Word("ይብሃል", 951.9, 952.3)])
        s2 = Sentence(2, 952.696, 952.696, "ዘሎ።", [Word("ዘሎ።", 952.696, 952.696)])
        s3 = Sentence(3, 952.736, 955.3, "እንተ ተጸውዕካ ጸገም ኣለካ ማለት ኣይኮነን።",
                      [Word("እንተ", 952.736, 953.0), Word("ኣይኮነን።", 954.9, 955.3)])
        cues = subs.build_cues([s1, s2, s3])
        for a, b in zip(cues, cues[1:]):
            self.assertGreaterEqual(b.start, a.end, f"{a.text!r} overlaps {b.text!r}")
            self.assertGreater(a.end, a.start)

    def test_long_geez_words_stay_on_two_lines(self):
        long_words = ["ብዝሓት", "ኤርትራውያን", "ተሻቂሎምቀኒማሎ", "ወረቀትካብዝረክብ", "ኣመታትዝገበረ",
                      "ሰብከይተረፈውን", "እዝጉዳይከመይዝኽይ", "ዘሎናይክሕምልከተን", "ንዲውክሓትእትጀምርሎ።"]
        words = [Word(t, i * 0.5, i * 0.5 + 0.4) for i, t in enumerate(long_words)]
        cues = subs.build_cues(split_sentences(words))
        for c in cues:
            self.assertLessEqual(len(subs.wrap_lines(c.text)), subs.MAX_LINES, c.text)


class TranslatedCueTests(unittest.TestCase):
    """English is longer than Tigrinya (found on video 1): cues must still fit 2 lines and never overlap."""

    def test_long_translation_is_cut_into_two_line_pieces(self):
        from common.transcript import Sentence
        s1 = Sentence(1, 0.0, 3.0, "ሀ ለ", [Word("ሀ", 0.0, 1.4), Word("ለ", 1.6, 3.0)])
        s2 = Sentence(2, 3.5, 4.0, "ሐ", [Word("ሐ", 3.5, 4.0)])
        text = ("Since five European countries announced they would deport refugees to Rwanda, "
                "if the question has been keeping you awake, this video is for you, so watch it.")
        out, missing = subs.translated_cues(subs.build_cues([s1, s2]), {1: text, 2: "Yes."})
        self.assertEqual(missing, [])
        self.assertGreater(len(out), 1)
        for a, b, chunk in out:
            self.assertLessEqual(len(subs.wrap_lines(chunk)), subs.MAX_LINES, chunk)
            self.assertLess(a, b)
        for (a1, b1, _), (a2, b2, _) in zip(out, out[1:]):
            self.assertLessEqual(b1, a2)
        self.assertEqual(" ".join(c for _, _, c in out[:-1]), text)


class SrtValidationTests(unittest.TestCase):
    def test_detects_overlap_and_bad_block(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.srt"
            p.write_text("1\n00:00:01,000 --> 00:00:03,000\nA\n\n2\n00:00:02,000 --> 00:00:04,000\nB\n\n"
                         "3\nnot a time\nC\n", encoding="utf-8")
            errors, _ = subs.validate_srt(p)
            self.assertTrue(any("overlaps" in e for e in errors))
            self.assertTrue(any("not valid" in e for e in errors))


class FlowTests(unittest.TestCase):
    @unittest.skipUnless(ffmpeg.which("ffprobe"), "ffprobe missing")
    def test_prepare_build_check_in_folder_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix="subs test ") as tmp:
            folder = Path(tmp) / "My Video (Ep 3)"
            folder.mkdir()
            data = Path(tmp) / "plugin data"
            os.environ["YOUTUBE_STUDIO_ENV"] = str(Path(tmp) / "none.env")
            try:
                tokens = [{"text": t, "start": s, "end": e, "type": "word"} for t, s, e in
                          [("ሰላም", 0.2, 0.6), ("ኩልኹም።", 0.7, 1.4), ("ሎሚ", 2.0, 2.4), ("ንዛረብ።", 2.5, 3.2)]]
                (folder / "scribe.json").write_text(json.dumps({"words": tokens}, ensure_ascii=False), encoding="utf-8")
                ffmpeg.run(["-f", "lavfi", "-i", "color=c=black:s=320x240:d=4", "-c:v", "libx264",
                            "-preset", "ultrafast", folder / "video.mp4"])
                self.assertEqual(subs.main(["prepare", str(folder), "--data-dir", str(data)]), 0)
                self.assertTrue((folder / "subtitles" / "ti.srt").is_file())
                self.assertTrue((data / "glossary.md").is_file())
                self.assertEqual(subs.main(["build", str(folder), "--lang", "en"]), 1)  # nothing translated yet
                (folder / "subtitles" / "translations" / "en.json").write_text(
                    json.dumps({"1": "Hello everyone.", "2": "Today we talk."}), encoding="utf-8")
                self.assertEqual(subs.main(["build", str(folder), "--lang", "en"]), 0)
                self.assertEqual(subs.main(["check", str(folder)]), 0)
                srt = (folder / "subtitles" / "en.srt").read_text(encoding="utf-8")
                self.assertIn("00:00:00,200 --> ", srt)
                self.assertIn("Today we talk.", srt)
            finally:
                os.environ.pop("YOUTUBE_STUDIO_ENV", None)



class FillerMergeTests(unittest.TestCase):
    def test_zero_length_filler_joins_previous_cue(self):
        from common.transcript import Sentence
        s1 = Sentence(1, 0.0, 2.0, "ሀ ለ", [Word("ሀ", 0.0, 0.9), Word("ለ", 1.0, 2.0)])
        s2 = Sentence(2, 2.4, 2.4, "ዘሎ።", [Word("ዘሎ።", 2.4, 2.4)])
        s3 = Sentence(3, 2.45, 4.0, "ሐ", [Word("ሐ", 2.45, 4.0)])
        out, missing = subs.translated_cues(subs.build_cues([s1, s2, s3]),
                                            {1: "It is said they may be called.", 2: "So they say.", 3: "Next."})
        self.assertEqual(missing, [])
        self.assertEqual([t for _, _, t in out], ["It is said they may be called. So they say.", "Next."])


if __name__ == "__main__":
    unittest.main()
