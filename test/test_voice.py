"""Tests for the voice clone helper. A fake ElevenLabs client is used; nothing is uploaded.
Run: python -m unittest discover -s test -v"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "skills" / "voice" / "scripts"))
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "skills" / "setup" / "scripts"))

from common import config, ffmpeg  # noqa: E402
from common.config import Config  # noqa: E402
from common.elevenlabs import ElevenLabs  # noqa: E402
import check_setup  # noqa: E402
import voice  # noqa: E402


class FakeClient:
    def __init__(self, can_clone=True, used=1, limit=10):
        self.sub = {"tier": "starter", "can_use_instant_voice_cloning": can_clone,
                    "voice_slots_used": used, "voice_limit": limit,
                    "character_count": 1000, "character_limit": 30000}
        self.uploads, self.spoken = [], []

    def subscription(self):
        return self.sub

    def add_voice(self, name, files, **kw):
        self.uploads.append((name, [str(f) for f in files]))
        return {"voice_id": "VOICE123", "requires_verification": False}

    def tts(self, text, voice_id, out, **kw):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"mp3")
        self.spoken.append((kw.get("language_code"), voice_id))


def run(*argv) -> tuple[int, dict]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = voice.main(list(argv))
    return code, json.loads(buf.getvalue())


class ProblemTests(unittest.TestCase):
    def f(self, seconds, mean=-20.0, peak=-6.0, pause=0.05, name="rec.m4a"):
        return {"file": name, "seconds": seconds, "mean_db": mean, "peak_db": peak,
                "pause_share": pause}

    def test_too_short_must_be_fixed(self):
        must, _ = voice.problems([self.f(40)])
        self.assertTrue(any("at least 1 minute" in m for m in must))

    def test_good_recording_has_no_must_fix(self):
        must, notes = voice.problems([self.f(110)])
        self.assertEqual(must, [])
        self.assertEqual(notes, [])

    def test_tiny_file_quiet_clipped_pauses(self):
        must, notes = voice.problems([self.f(100), self.f(3, mean=-40, peak=0.0, pause=0.5,
                                                         name="b.mp3")])
        self.assertTrue(any("shorter than 5 seconds" in m for m in must))
        text = " ".join(notes)
        for word in ("very quiet", "distorted", "long pauses"):
            self.assertIn(word, text)


class SetEnvTests(unittest.TestCase):
    def test_replaces_line_and_keeps_others(self):
        with tempfile.TemporaryDirectory(prefix="env test ") as tmp:
            env = Path(tmp) / ".env"
            env.write_text("# comment\nELEVENLABS_API_KEY=abc\nELEVENLABS_VOICE_ID=\n", encoding="utf-8")
            config.set_env_value(env, "ELEVENLABS_VOICE_ID", "V1")
            config.set_env_value(env, "NEW_KEY", "x")
            self.assertEqual(env.read_text(encoding="utf-8"),
                             "# comment\nELEVENLABS_API_KEY=abc\nELEVENLABS_VOICE_ID=V1\nNEW_KEY=x\n")


class CloneGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="voice data ")
        self.data = Path(self.tmp.name)
        (self.data / ".env").write_text("ELEVENLABS_API_KEY=test\nELEVENLABS_VOICE_ID=\n"
                                        "TARGET_LANGUAGES=en,ar,am\n", encoding="utf-8")
        (self.data / "voice").mkdir()
        (self.data / "voice" / "sample.mp3").write_bytes(b"fake mp3")
        self.client = FakeClient()
        self._orig = voice.make_client
        voice.make_client = lambda cfg: self.client

    def tearDown(self):
        voice.make_client = self._orig
        self.tmp.cleanup()

    def test_needs_own_voice_then_yes(self):
        code, out = run("clone", "--data-dir", str(self.data))
        self.assertEqual((code, out["status"]), (2, "ask"))
        code, out = run("clone", "--own-voice", "--data-dir", str(self.data))
        self.assertEqual((code, out["status"]), (2, "confirm"))
        self.assertEqual(self.client.uploads, [])

    def test_clone_saves_voice_id_and_consent(self):
        code, out = run("clone", "--own-voice", "--yes", "--data-dir", str(self.data))
        self.assertEqual((code, out["voice_id"]), (0, "VOICE123"))
        self.assertIn("ELEVENLABS_VOICE_ID=VOICE123", (self.data / ".env").read_text(encoding="utf-8"))
        consent = json.loads((self.data / "voice" / "consent.json").read_text(encoding="utf-8"))
        self.assertEqual(consent["voice_id"], "VOICE123")
        # A second clone is refused unless --replace.
        code, out = run("clone", "--own-voice", "--yes", "--data-dir", str(self.data))
        self.assertEqual((code, out["status"]), (2, "ask"))
        self.assertEqual(len(self.client.uploads), 1)

    def test_plan_without_cloning_stops(self):
        self.client.sub["can_use_instant_voice_cloning"] = False
        code, out = run("clone", "--own-voice", "--yes", "--data-dir", str(self.data))
        self.assertEqual(code, 2)
        self.assertEqual(self.client.uploads, [])
        code, out = run("account", "--data-dir", str(self.data))
        self.assertEqual((code, out["can_clone"]), (2, False))

    def test_sample_costs_then_speaks_each_language(self):
        config.set_env_value(self.data / ".env", "ELEVENLABS_VOICE_ID", "VOICE123")
        code, out = run("sample", "--data-dir", str(self.data))
        self.assertEqual((code, out["status"]), (2, "confirm"))
        self.assertGreater(out["estimated_credits"], 0)
        code, out = run("sample", "--yes", "--data-dir", str(self.data))
        self.assertEqual(code, 0)
        self.assertEqual([lang for lang, _ in self.client.spoken], ["en", "ar", "am"])


@unittest.skipUnless(ffmpeg.which("ffmpeg"), "ffmpeg missing")
class PrepareTests(unittest.TestCase):
    def test_prepare_joins_trims_and_levels(self):
        with tempfile.TemporaryDirectory(prefix="voice prep ") as tmp:
            tmp = Path(tmp)
            files = []
            for i, secs in enumerate((100, 90)):  # 190 s in total, quiet tone with a pause
                f = tmp / f"my rec {i}.m4a"
                ffmpeg.run(["-f", "lavfi", "-i", f"sine=frequency={300 + i * 100}:duration={secs}",
                            "-af", "volume=-30dB", "-c:a", "aac", f])
                files.append(str(f))
            code, out = run("prepare", *files, "--data-dir", str(tmp / "data dir"))
            self.assertEqual(code, 0, out)
            self.assertAlmostEqual(out["sample_seconds"], voice.MAX_SAMPLE, delta=1.0)
            self.assertGreater(out["sample_mean_db"], -26)
            self.assertTrue(Path(out["sample"]).is_file())



class PerLanguageVoiceTests(unittest.TestCase):
    """Client request 2026-11-29: English uses its own clone (keeps his accent), others the main one."""

    def test_voice_model_and_strength_per_language(self):
        from common.config import Config
        cfg = Config(env_file=None, values={"ELEVENLABS_VOICE_ID": "MAIN", "ELEVENLABS_VOICE_ID_EN": "ENG",
                                            "ELEVENLABS_MODEL_ID": "eleven_v4", "ELEVENLABS_MODEL_ID_EN": "eleven_v3",
                                            "ELEVENLABS_CLONE_STRENGTH_EN": "0.5"})
        self.assertEqual(cfg.voice_for("en"), "ENG")
        self.assertEqual(cfg.voice_for("am"), "MAIN")
        self.assertEqual(cfg.model_for("en"), "eleven_v3")
        self.assertEqual(cfg.model_for("ar"), "eleven_v4")
        self.assertIsNone(cfg.voice_settings_for("en"))  # English is on v3 here: no Clone Strength
        self.assertIsNone(cfg.voice_settings_for("en", "eleven_multilingual_v2"))
        self.assertEqual(cfg.voice_settings_for("en", "eleven_v4"), {"clone_strength": 0.5})
        self.assertIsNone(cfg.voice_settings_for("ar"))
        empty = Config(env_file=None, values={"ELEVENLABS_VOICE_ID": "MAIN", "ELEVENLABS_VOICE_ID_EN": ""})
        self.assertEqual(empty.voice_for("en"), "MAIN")
        self.assertEqual(empty.model_for("en"), "eleven_v4")

    def test_sample_uses_english_voice(self):
        with tempfile.TemporaryDirectory(prefix="voice lang ") as tmp:
            data = Path(tmp)
            (data / ".env").write_text("ELEVENLABS_API_KEY=t\nELEVENLABS_VOICE_ID=MAIN\nELEVENLABS_VOICE_ID_EN=ENG\n",
                                       encoding="utf-8")
            client = FakeClient()
            orig = voice.make_client
            voice.make_client = lambda cfg: client
            try:
                code, out = run("sample", "--lang", "en,am", "--yes", "--data-dir", str(data))
            finally:
                voice.make_client = orig
            self.assertEqual(code, 0)
            self.assertEqual(client.spoken, [("en", "ENG"), ("am", "MAIN")])

    def test_sample_text_and_strength_only_on_v4(self):
        with tempfile.TemporaryDirectory(prefix="voice text ") as tmp:
            data = Path(tmp)
            (data / ".env").write_text("ELEVENLABS_API_KEY=t\nELEVENLABS_VOICE_ID=MAIN\n"
                                       "ELEVENLABS_CLONE_STRENGTH_EN=0.5\n", encoding="utf-8")
            orig = voice.make_client
            voice.make_client = lambda cfg: FakeClient()
            try:
                args = ("sample", "--lang", "en", "--text", "My own text.", "--data-dir", str(data))
                self.assertEqual(run(*args)[1]["estimated_credits"], 12)
                v4 = run(*args, "--model", "eleven_v4", "--yes")[1]["used"]["en"]
                v2 = run(*args, "--model", "eleven_multilingual_v2", "--yes")[1]["used"]["en"]
                code, _ = run("sample", "--lang", "en,ar", "--text", "Hi.", "--data-dir", str(data))
            finally:
                voice.make_client = orig
            self.assertEqual(v4["settings"], {"clone_strength": 0.5})
            self.assertIsNone(v2["settings"])
            self.assertEqual(code, 2)


class ConnectTests(unittest.TestCase):
    """A new PC: use the voices that already exist in his account (2026-12-01)."""

    VOICES = [
        {"voice_id": "MAIN", "name": "Main", "category": "cloned", "is_owner": True},
        {"voice_id": "PRO", "name": "English Pro", "category": "professional", "is_owner": True,
         "fine_tuning": {"state": {"eleven_multilingual_v2": "fine_tuned", "eleven_v4": "queued"}}},
        {"voice_id": "STOCK", "name": "Ready-made", "category": "premade"},
        {"voice_id": "OTHER", "name": "Someone else", "category": "cloned", "is_owner": False},
    ]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="voice connect ")
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.env = self.data / ".env"
        self.env.write_text("ELEVENLABS_API_KEY=t\nTARGET_LANGUAGES=en,am\n", encoding="utf-8")
        client = ElevenLabs("key")
        client.voices = lambda: self.VOICES
        self.client = client
        orig = voice.make_client
        voice.make_client = lambda cfg: client
        self.addCleanup(setattr, voice, "make_client", orig)

    def connect(self, *argv):
        return run("connect", *argv, "--data-dir", str(self.data))

    def test_list_shows_only_his_own_voices(self):
        out = run("list", "--data-dir", str(self.data))[1]
        self.assertEqual([v["voice_id"] for v in out["voices"]], ["MAIN", "PRO"])
        self.assertEqual(out["voices"][1]["trained_on"], ["eleven_multilingual_v2"])

    def test_connect_asks_first_then_saves(self):
        args = ("--voice", "PRO", "--for-lang", "en", "--model", "eleven_multilingual_v2")
        before = self.env.read_text(encoding="utf-8")
        self.assertEqual(self.connect(*args)[1]["status"], "confirm")
        self.assertEqual(self.env.read_text(encoding="utf-8"), before)
        self.assertEqual(self.connect(*args, "--yes")[0], 0)
        text = self.env.read_text(encoding="utf-8")
        self.assertIn("ELEVENLABS_VOICE_ID_EN=PRO", text)
        self.assertIn("ELEVENLABS_MODEL_ID_EN=eleven_multilingual_v2", text)
        self.assertNotIn("ELEVENLABS_MODEL_ID=", text)  # the main model must not change

    def test_connect_saves_clone_strength_for_accent_1(self):
        self.VOICES[1]["fine_tuning"]["state"]["eleven_v4"] = "fine_tuned"
        self.addCleanup(self.VOICES[1]["fine_tuning"]["state"].__setitem__, "eleven_v4", "queued")
        args = ("--voice", "PRO", "--for-lang", "en", "--model", "eleven_v4", "--clone-strength", "0.5")
        self.assertEqual(self.connect(*args, "--yes")[0], 0)
        text = self.env.read_text(encoding="utf-8")
        self.assertIn("ELEVENLABS_MODEL_ID_EN=eleven_v4", text)
        self.assertIn("ELEVENLABS_CLONE_STRENGTH_EN=0.5", text)
        self.assertEqual(self.connect("--voice", "MAIN", "--for-lang", "am", "--clone-strength", "0.5",
                                      "--yes")[0], 2)  # not a Professional voice

    def test_wrong_voice_or_model_is_never_saved(self):
        before = self.env.read_text(encoding="utf-8")
        for args in (("--voice", "STOCK"), ("--voice", "OTHER"), ("--voice", "NOPE"),
                     ("--voice", "PRO", "--for-lang", "en", "--model", "eleven_v4"),  # not trained yet
                     ("--voice", "MAIN", "--model", "eleven_multilingual_v2")):       # would break Amharic
            self.assertEqual(self.connect(*args, "--yes")[0], 2, args)
        self.assertEqual(self.env.read_text(encoding="utf-8"), before)

    def test_setup_check_finds_wrong_voice_settings(self):
        def check(**values):
            cfg = Config(env_file=None, values={"ELEVENLABS_API_KEY": "t",
                                                "TARGET_LANGUAGES": "en,am", **values})
            with mock.patch("common.elevenlabs.ElevenLabs", return_value=self.client):
                return check_setup.check_voices(cfg)
        pro = {"ELEVENLABS_VOICE_ID_EN": "PRO", "ELEVENLABS_MODEL_ID_EN": "eleven_multilingual_v2"}
        self.assertEqual(check(ELEVENLABS_VOICE_ID="MAIN", **pro).status, "ok")
        self.assertEqual(check(ELEVENLABS_VOICE_ID="MAIN").status, "warn")  # Professional voice unused
        self.assertEqual(check(ELEVENLABS_VOICE_ID="GONE", **pro).status, "fail")
        self.assertEqual(check(**pro).status, "fail")                       # Amharic has no voice
        self.assertEqual(check(ELEVENLABS_VOICE_ID="MAIN", ELEVENLABS_VOICE_ID_EN="PRO").status, "fail")


if __name__ == "__main__":
    unittest.main()
