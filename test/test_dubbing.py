"""Tests for Agent 2 (dubbing). Uses the free test voice; never calls ElevenLabs.
Run: python -m unittest discover -s test -v"""

from __future__ import annotations

import array
import json
import wave
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "skills" / "dubbing" / "scripts"))

from common import ffmpeg  # noqa: E402
import dubbing  # noqa: E402


class FitTests(unittest.TestCase):
    def seg(self, i, start, slot_end, seconds, text="x" * 40):
        s = dubbing.Segment(i, start, slot_end, text, "translation", f"s{i}.wav", seconds)
        return s

    def test_fit_report_classifies(self):
        segs = [self.seg(1, 0, 4, 3.0),      # fits
                self.seg(2, 4, 8, 4.4),      # 1.10x -> sped up slightly
                self.seg(3, 8, 10, 3.0)]     # 1.50x -> needs rewrite
        rep = dubbing.fit_report(segs)
        self.assertEqual(rep["fit_without_change"], 1)
        self.assertEqual(rep["sped_up_slightly"], 1)
        self.assertEqual(rep["need_shorter_rewrite"], 1)
        self.assertEqual(rep["rewrite"][0]["id"], 3)
        self.assertLess(rep["rewrite"][0]["target_characters"], 40)

    def test_cache_key_changes_with_text_only(self):
        a = self.seg(1, 0, 1, 0, "hello")
        b = self.seg(1, 0, 1, 0, "hello")
        c = self.seg(1, 0, 1, 0, "hello!")
        k = lambda s: dubbing.seg_key(s, "en", "elevenlabs", "voice", "eleven_v4")  # noqa: E731
        self.assertEqual(k(a), k(b))
        self.assertNotEqual(k(a), k(c))


class JoinTests(unittest.TestCase):
    def seg(self, i, start, end, text):
        return dubbing.Segment(i, start, end, text, "translation")

    def test_split_sentence_becomes_one_line(self):
        segs = [self.seg(1, 0, 2.0, "If your asylum was rejected,"),
                self.seg(2, 2.4, 5.0, "you can still appeal."),
                self.seg(3, 5.2, 6.0, "Listen.")]
        out = dubbing.join_split_sentences(segs, {})
        self.assertEqual([s.id for s in out], [1, 3])
        self.assertEqual(out[0].text, "If your asylum was rejected, you can still appeal.")
        self.assertEqual((out[0].start, out[0].slot_end, out[0].joined), (0, 5.0, [1, 2]))

    def test_long_pause_gap_full_sentence_and_whole_rewrite(self):
        far = [self.seg(1, 0, 2.0, "Even people who"), self.seg(2, 4.0, 6.0, "got papers.")]
        self.assertEqual(len(dubbing.join_split_sentences(far, {})), 2)      # he paused 2 s: keep apart
        ended = [self.seg(1, 0, 2.0, "Hello."), self.seg(2, 2.1, 3.0, "Today.")]
        self.assertEqual(len(dubbing.join_split_sentences(ended, {})), 2)
        geez = [self.seg(1, 0, 2.0, "ሰላም።"), self.seg(2, 2.1, 3.0, "ንሓ")]
        self.assertEqual(len(dubbing.join_split_sentences(geez, {})), 2)     # Ethiopic full stop
        three = [self.seg(1, 0, 1, "a,"), self.seg(2, 1.1, 2, "b,"), self.seg(3, 2.1, 3, "c.")]
        out = dubbing.join_split_sentences(three, {"1-3": "A shorter whole."})
        self.assertEqual((len(out), out[0].text, out[0].joined), (1, "A shorter whole.", [1, 2, 3]))

    def test_a_word_repeated_where_halves_meet_is_said_once(self):
        self.assertEqual(dubbing.join_text("go home, or", "or move away."), "go home, or move away.")
        self.assertEqual(dubbing.join_text("መመለስ ይችላል፣ ወይም",
                                           "ወይም መሄድ።"),
                         "መመለስ ይችላል፣ ወይም መሄድ።")
        self.assertEqual(dubbing.join_text("one, two", "three."), "one, two three.")

    def test_rewrite_keys_can_name_a_joined_line(self):
        with tempfile.TemporaryDirectory(prefix="rw test ") as tmp:
            folder = Path(tmp)
            (folder / "dubbing" / "en").mkdir(parents=True)
            (folder / "dubbing" / "en" / "rewrites.json").write_text(
                json.dumps({"7": "x", "79-80": "y", "131": ""}), encoding="utf-8")
            self.assertEqual(dubbing.rewrites(folder, "en"), {7: "x", "79-80": "y", 131: ""})


class SilenceTests(unittest.TestCase):
    RATE = dubbing.RATE

    def clip(self, lead, speech, tail, level):
        half = int(self.RATE / 400)  # a simple 200 Hz square wave
        wave_ = [level if (i // half) % 2 else -level for i in range(int(speech * self.RATE))]
        return array.array("h", [0] * int(lead * self.RATE) + wave_ + [0] * int(tail * self.RATE))

    def test_edges_are_trimmed_with_a_margin(self):
        a, b = dubbing.speech_bounds(self.clip(0.3, 1.0, 0.8, 9000))
        self.assertAlmostEqual(a / self.RATE, 0.3 - dubbing.KEEP_LEAD, delta=0.02)
        self.assertAlmostEqual(b / self.RATE, 1.3 + dubbing.KEEP_TAIL, delta=0.02)

    def test_soft_ending_quiet_clip_and_silence_are_not_cut(self):
        soft_end = self.clip(0, 1.0, 0, 9000) + self.clip(0, 0.2, 0.5, 400)  # last 0.2 s is ~27 dB quieter
        self.assertGreaterEqual(dubbing.speech_bounds(soft_end)[1] / self.RATE, 1.2)
        a, b = dubbing.speech_bounds(self.clip(0.3, 1.0, 0.5, 60))  # a very quiet recording
        self.assertGreaterEqual((b - a) / self.RATE, 1.0)
        self.assertEqual(dubbing.speech_bounds(array.array("h", [0] * 500)), (0, 500))

    def test_parse_silences_also_reads_one_that_runs_to_the_end(self):
        log = ("[x] silence_start: -0.01\n[x] silence_end: 1.5 | silence_duration: 1.51\n"
               "[x] silence_start: 8.25\n")
        self.assertEqual(dubbing.parse_silences(log, 10.0), [(0.0, 1.5), (8.25, 1.75)])


@unittest.skipUnless(ffmpeg.which("ffmpeg"), "ffmpeg missing")
class FinishedTrackTests(unittest.TestCase):
    def make(self, folder, name, parts):
        """parts: ("t" or "s", seconds) = tone or silence."""
        args, labels = [], ""
        for i, (kind, secs) in enumerate(parts):
            src = (f"sine=frequency=300:sample_rate=44100:duration={secs}" if kind == "t"
                   else f"anullsrc=r=44100:cl=mono:d={secs}")
            args += ["-f", "lavfi", "-i", src]
            labels += f"[{i}:a]"
        out = folder / name
        ffmpeg.run([*args, "-filter_complex", f"{labels}concat=n={len(parts)}:v=0:a=1", out])
        return out

    def test_trimmed_copy_is_shorter_and_the_original_is_untouched(self):
        with tempfile.TemporaryDirectory(prefix="trim test ") as tmp:
            clip = self.make(Path(tmp), "seg 1.wav", [("t", 1.0), ("s", 0.8)])
            before = clip.read_bytes()
            out = dubbing.trimmed_clip(clip)
            self.assertAlmostEqual(dubbing.wav_seconds(out), 1.0 + dubbing.KEEP_TAIL, delta=0.03)
            with wave.open(str(out), "rb") as w:
                faded = array.array("h", w.readframes(w.getnframes()))
            self.assertLess(abs(faded[0]), 50)                    # starts quietly, no click
            self.assertEqual(clip.read_bytes(), before)
            self.assertEqual([f.name for f in out.parent.iterdir()], ["seg 1.wav"])  # no leftovers

    def test_long_pause_is_found_but_the_ending_is_not(self):
        with tempfile.TemporaryDirectory(prefix="pause test ") as tmp:
            track = self.make(Path(tmp), "en.mp3", [("t", 1), ("s", 2), ("t", 1), ("s", 5)])
            pauses = dubbing.finished_pauses(track, 0.0, 4.0, 9.0)
            self.assertEqual(len(pauses), 1)
            self.assertAlmostEqual(pauses[0][0], 1.0, delta=0.1)
            self.assertAlmostEqual(pauses[0][1], 2.0, delta=0.1)


@unittest.skipUnless(ffmpeg.which("ffmpeg"), "ffmpeg missing")
class FlowTests(unittest.TestCase):
    def test_full_flow_with_test_voice(self):
        with tempfile.TemporaryDirectory(prefix="dub test ") as tmp:
            folder = Path(tmp) / "My Video (Ep 4)"
            folder.mkdir()
            os.environ["YOUTUBE_STUDIO_ENV"] = str(Path(tmp) / "none.env")
            os.environ["TARGET_LANGUAGES"] = "en"
            try:
                tokens = []
                for i, (s, e) in enumerate([(0.5, 2.5), (3.0, 5.0), (5.6, 6.6)]):
                    tokens.append({"text": f"ቃል{i}።", "start": s, "end": e, "type": "word"})
                (folder / "scribe.json").write_text(json.dumps({"words": tokens}, ensure_ascii=False), encoding="utf-8")
                ffmpeg.run(["-f", "lavfi", "-i", "color=c=black:s=320x240:d=8", "-c:v", "libx264",
                            "-preset", "ultrafast", folder / "video.mp4"])
                self.assertEqual(dubbing.main(["prepare", str(folder)]), 0)
                self.assertEqual(dubbing.main(["tts", str(folder), "--lang", "en", "--provider", "test"]), 1)  # no translations
                tdir = folder / "subtitles" / "translations"
                tdir.mkdir(parents=True)
                # sentence 3's slot runs to the end of the video (~2.3 s); ~90 chars of test speech
                # (~5.8 s) is far too long and must be rewritten
                (tdir / "en.json").write_text(json.dumps({"1": "Hello.", "2": "Today we talk.",
                                                          "3": "This line is much too long for its slot, "
                                                               "so the agent must ask for a shorter version."}),
                                              encoding="utf-8")
                self.assertEqual(dubbing.main(["tts", str(folder), "--lang", "en", "--provider", "test"]), 0)
                self.assertEqual(dubbing.main(["assemble", str(folder), "--lang", "en"]), 1)   # needs rewrite
                (folder / "dubbing" / "en" / "rewrites.json").write_text(json.dumps({"3": "Too long."}), encoding="utf-8")
                self.assertEqual(dubbing.main(["tts", str(folder), "--lang", "en", "--provider", "test"]), 0)
                self.assertEqual(dubbing.main(["assemble", str(folder), "--lang", "en"]), 0)
                out = folder / "audio" / "en.mp3"
                self.assertTrue(out.is_file())
                self.assertAlmostEqual(ffmpeg.duration(out), 8.0, delta=0.15)
                # elevenlabs without --yes never spends credits: it stops and asks (or errors without a voice)
                self.assertIn(dubbing.main(["tts", str(folder), "--lang", "en", "--voice", "abc"]), (1, 2))
            finally:
                os.environ.pop("YOUTUBE_STUDIO_ENV", None)
                os.environ.pop("TARGET_LANGUAGES", None)


if __name__ == "__main__":
    unittest.main()
