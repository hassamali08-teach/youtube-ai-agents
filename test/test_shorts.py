"""Tests for the transcript helper and Agent 1 (Shorts).

Run from the repo root:  python -m unittest discover -s test -v
The render test builds a tiny video in a temp folder WITH SPACES.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "skills" / "shorts" / "scripts"))

from common import ffmpeg  # noqa: E402
from common.fonts import find_geez_font  # noqa: E402
from common.transcript import Word, compact, split_sentences  # noqa: E402
import shorts  # noqa: E402


def words(spec):
    """spec: list of (text, start, end)."""
    return [Word(t, s, e) for t, s, e in spec]


class TranscriptTests(unittest.TestCase):
    def test_split_on_geez_full_stop(self):
        ws = words([("ሰላም", 0.0, 0.4), ("ኩልኹም።", 0.5, 1.0), ("ሎሚ", 1.2, 1.5), ("ንዛረብ።", 1.6, 2.0)])
        s = split_sentences(ws)
        self.assertEqual([x.text for x in s], ["ሰላም ኩልኹም።", "ሎሚ ንዛረብ።"])
        self.assertEqual((s[1].start, s[1].end), (1.2, 2.0))

    def test_split_on_long_pause_without_punctuation(self):
        ws = words([("ሓደ", 0.0, 0.4), ("ክልተ", 0.5, 0.9), ("ሰለስተ", 2.5, 2.9)])
        self.assertEqual(len(split_sentences(ws)), 2)

    def test_compact_format(self):
        s = split_sentences(words([("ሰላም።", 61.25, 62.0)]))
        self.assertEqual(compact(s), "1 [01:01.2-01:02.0] ሰላም።")


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.sentences = split_sentences(words([
            ("ሀ።", 0.0, 1.0), ("ለ።", 2.0, 3.0), ("ሐ።", 4.0, 5.0), ("መ።", 6.0, 7.0)]))

    def test_snap_never_cuts_into_neighbours(self):
        start, end = shorts.snap(self.sentences, 2, 3)
        self.assertGreaterEqual(start, 1.0)   # not before sentence 1 ends
        self.assertLessEqual(start, 2.0)
        self.assertGreaterEqual(end, 5.0)
        self.assertLessEqual(end, 6.0)        # not after sentence 4 starts

    def test_ass_has_highlight_and_escapes(self):
        ws = words([("ሰላም", 10.0, 10.5), ("{x}", 10.6, 11.0), ("ኩልኹም።", 11.1, 11.6)])
        ass = shorts.build_ass(ws, 9.9, 12.0, "Ebrima", caption_hex="FFFFFF",
                               highlight_hex="FFD400", layout="crop", cta_text="aklilu.co")
        self.assertIn("PlayResX: 1080", ass)
        self.assertIn("&H0000D4FF", ass)          # FFD400 as ASS BGR
        self.assertNotIn("{x}", ass)              # braces escaped
        self.assertIn("Style: Caption,Ebrima", ass)
        self.assertIn(",CTA,", ass)
        self.assertIn("0:00:00.10", ass)          # times are relative to the clip start

    def test_phrase_items_clip_and_split(self):
        items = [(10.0, 14.0, "Most people say you need a lot of money to start a business."),
                 (20.0, 22.0, "Outside the clip.")]
        out = shorts.phrase_items(items, 11.0, 15.0, max_chars=30)
        self.assertTrue(all(len(t) <= 30 for _, _, t in out))
        self.assertGreater(len(out), 1)
        self.assertAlmostEqual(out[0][0], 0.0)          # clipped to the Short's start
        self.assertLessEqual(out[-1][1], 3.0 + 1e-6)    # ends at the cue end (14 - 11)
        ass = shorts.build_ass_phrases(out, 4.0, "Arial", caption_hex="FFFFFF", layout="crop")
        self.assertEqual(ass.count("Dialogue: 0,"), len(out))

    def test_tail_of_the_sentence_before_is_not_captioned(self):
        # the sentence before runs 0.12 s into the Short: its text must not flash or pile up
        items = [(5.0, 10.12, "Because a new law does not affect everyone in the same way."),
                 (10.15, 13.0, "So before you panic or worry, make sure.")]
        out = shorts.phrase_items(items, 10.0, 13.0, max_chars=30)
        self.assertEqual(out[0][2], "So before you panic or worry,")

    def test_last_words_at_the_end_of_the_short_are_kept(self):
        items = [(10.0, 13.0, "The country simply lost all of the money.")]
        out = shorts.phrase_items(items, 9.0, 12.0, max_chars=30)
        self.assertTrue(out[-1][2].endswith("money."))
        self.assertLessEqual(out[-1][1], 3.0 + 1e-6)

    def test_right_to_left_captions_are_marked(self):
        def build(rtl):
            return shorts.build_ass_phrases([(0.0, 1.0, "لنبدأ بإسرائيل.")], 1.0, "Arial",
                                            caption_hex="FFFFFF", layout="fit", rtl=rtl)
        self.assertIn(",,{" + chr(92) + "fe-1}" + chr(0x200F) + "لنبدأ", build(True))
        self.assertNotIn("fe-1", build(False))

    def test_translated_phrases_never_overlap(self):
        items = [(0.0, 0.05, "one"), (0.05, 0.1, "two"), (0.1, 1.0, "three")]
        ass = shorts.build_ass_phrases(items, 1.0, "Arial", caption_hex="FFFFFF", layout="fit")
        times = [ln.split(",")[1:3] for ln in ass.splitlines() if ln.startswith("Dialogue: 0,")]
        self.assertEqual(len(times), 3)
        for (_, end), (start, _) in zip(times, times[1:]):
            self.assertLessEqual(end, start)

    def test_captions_never_overlap(self):
        # words 0.06 s apart across a phrase break: the old code held the last word 0.45 s
        ws = words([(f"ቃላት{i}", i * 0.5, i * 0.5 + 0.44) for i in range(12)])
        ass = shorts.build_ass(ws, 0.0, 6.0, "Ebrima", caption_hex="FFFFFF",
                               highlight_hex="FFD400", layout="crop")
        spans = []
        for line in ass.splitlines():
            if line.startswith("Dialogue: 0,"):
                a, b = line.split(",")[1:3]
                to_s = lambda t: int(t[0]) * 3600 + int(t[2:4]) * 60 + float(t[5:])  # noqa: E731
                spans.append((to_s(a), to_s(b)))
        spans.sort()
        for (a1, b1), (a2, b2) in zip(spans, spans[1:]):
            self.assertLessEqual(b1, a2 + 1e-6)

    def test_caption_groups_respect_limits(self):
        ws = words([(f"ቃል{i}", i, i + 0.5) for i in range(10)])
        for g in shorts.caption_groups(ws):
            self.assertLessEqual(len(g), shorts.CAPTION_MAX_WORDS)


@unittest.skipUnless(ffmpeg.which("ffmpeg") and find_geez_font(), "ffmpeg or a Ge'ez font missing")
class RenderTests(unittest.TestCase):
    def test_full_flow_in_folder_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix="shorts test ") as tmp:
            folder = Path(tmp) / "My Video (Ep 2)"
            folder.mkdir()
            os.environ["YOUTUBE_STUDIO_ENV"] = str(Path(tmp) / "none.env")
            try:
                # 40 s video, 8 sentences of 4 words
                tokens, t = [], 0.3
                for i in range(8):
                    for j in range(4):
                        text = "ቃል" + ("።" if j == 3 else "")
                        tokens.append({"text": text, "start": round(t, 2), "end": round(t + 0.9, 2), "type": "word"})
                        t += 1.0
                    t += 0.6
                (folder / "scribe.json").write_text(json.dumps({"words": tokens}, ensure_ascii=False), encoding="utf-8")
                ffmpeg.run(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=40",
                            "-f", "lavfi", "-i", "sine=frequency=300:duration=40",
                            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest",
                            folder / "edited.mp4"])

                self.assertEqual(shorts.main(["prepare", str(folder)]), 0)
                plan = {"shorts": [{"id": 1, "start_sentence": 2, "end_sentence": 5, "title": "ፈተና"}]}
                (folder / "shorts" / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
                self.assertEqual(shorts.main(["check", str(folder)]), 0)
                self.assertEqual(shorts.main(["render", str(folder)]), 2)   # not approved yet
                self.assertEqual(shorts.main(["approve", str(folder)]), 0)
                self.assertEqual(shorts.main(["render", str(folder)]), 0)

                out = folder / "shorts" / "short-01.mp4"
                self.assertEqual(ffmpeg.video_size(out), (1080, 1920))
                self.assertLessEqual(ffmpeg.duration(out), 60)
                meta = json.loads((folder / "shorts" / "shorts.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["shorts"][0]["title"], "ፈተና")
                self.assertEqual(shorts.main(["preview", str(folder)]), 0)
                self.assertTrue((folder / "shorts" / "preview" / "short-01.png").is_file())
                studio = json.loads((folder / "studio.json").read_text(encoding="utf-8"))
                self.assertEqual(studio["agents"]["shorts"]["status"], "rendered")

                # Agent 4: dubbed Short in English (test voice, no ElevenLabs)
                self.assertEqual(shorts.main(["render", str(folder), "--lang", "en"]), 1)  # no dub yet
                sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "skills" / "dubbing" / "scripts"))
                import dubbing
                tdir = folder / "subtitles" / "translations"
                tdir.mkdir(parents=True)
                (tdir / "en.json").write_text(json.dumps({str(i): "Word." for i in range(1, 9)}), encoding="utf-8")
                os.environ["TARGET_LANGUAGES"] = "en"
                self.assertEqual(dubbing.main(["prepare", str(folder)]), 0)
                self.assertEqual(dubbing.main(["tts", str(folder), "--lang", "en", "--provider", "test"]), 0)
                self.assertEqual(dubbing.main(["assemble", str(folder), "--lang", "en"]), 0)
                self.assertEqual(shorts.main(["render", str(folder), "--lang", "en"]), 0)
                dubbed = folder / "shorts" / "en" / "short-01.mp4"
                self.assertEqual(ffmpeg.video_size(dubbed), (1080, 1920))
                self.assertAlmostEqual(ffmpeg.duration(dubbed), ffmpeg.duration(out), delta=0.2)
            finally:
                os.environ.pop("YOUTUBE_STUDIO_ENV", None)
                os.environ.pop("TARGET_LANGUAGES", None)

    def test_too_long_plan_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="shorts long ") as tmp:
            folder = Path(tmp)
            sentences = split_sentences(words([(f"ቃል{i}።", i * 10.0, i * 10.0 + 9.0) for i in range(10)]))
            (folder / "shorts").mkdir()
            from common.transcript import sentences_to_json
            (folder / "shorts" / "sentences.json").write_text(json.dumps(sentences_to_json(sentences)), encoding="utf-8")
            plan = {"shorts": [{"id": 1, "start_sentence": 1, "end_sentence": 8, "title": "x"}]}
            (folder / "shorts" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            _, errors, _ = shorts.check_plan(folder, 60.0)
            self.assertTrue(any("longer than 60s" in e for e in errors))


if __name__ == "__main__":
    unittest.main()


class LayoutDefaultTests(unittest.TestCase):
    """Decided 2026-11-28: his edits are graphics-heavy, so Shorts show the whole frame."""

    def test_default_layout_is_fit(self):
        from common.config import Config
        self.assertEqual(shorts.layout_of(Config(env_file=None, values={})), "fit")
        self.assertEqual(shorts.layout_of(Config(env_file=None, values={"SHORTS_LAYOUT": "crop"})), "crop")
        self.assertEqual(shorts.layout_of(Config(env_file=None, values={"SHORTS_LAYOUT": "odd"})), "fit")
