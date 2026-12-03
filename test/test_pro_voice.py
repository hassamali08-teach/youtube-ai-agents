"""Tests for the Professional Voice Clone commands. A fake client is used; nothing is uploaded.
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

from common import ffmpeg  # noqa: E402
from common.elevenlabs import ElevenLabs, ElevenLabsError  # noqa: E402
import pro  # noqa: E402


def rejected() -> ElevenLabsError:
    exc = ElevenLabsError("refused")
    exc.rejected = True
    return exc


class FakeClient:
    def __init__(self):
        self.created, self.uploads, self.trained = [], [], []
        self.create_error = self.upload_error = None
        self.pvc_allowed, self.verified, self.training = True, False, {}
        self.can_train = False

    def subscription(self):
        return {"can_use_professional_voice_cloning": self.pvc_allowed}

    def create_pvc(self, name, language, **kw):
        if self.create_error:
            raise self.create_error
        self.created.append((name, language))
        return {"voice_id": "PVC1"}

    def add_pvc_samples(self, voice_id, files, **kw):
        if self.upload_error and len(self.uploads) == 1:
            raise self.upload_error
        self.uploads.append((voice_id, [Path(f).name for f in files]))

    def voice(self, voice_id):
        return {"name": "Pro", "voice_verification": {"is_verified": self.verified},
                "fine_tuning": {"state": self.training,
                                "is_allowed_to_fine_tune": self.can_train}}

    def train_pvc(self, voice_id, model):
        self.trained.append((voice_id, model))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pro voice ")
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.env = self.data / ".env"
        self.env.write_text("ELEVENLABS_API_KEY=t\nELEVENLABS_VOICE_ID=MAIN\n"
                            "ELEVENLABS_VOICE_ID_EN=INSTANT\n", encoding="utf-8")
        self.client = FakeClient()
        patch = mock.patch.object(pro, "make_client", lambda cfg: self.client)
        patch.start()
        self.addCleanup(patch.stop)

    def run_cmd(self, cmd, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = pro.main([cmd, "--for-lang", "en", "--data-dir", str(self.data), *argv])
        return code, json.loads(buf.getvalue())

    def prepared(self, minutes=35.0):
        folder = self.data / "voice" / "pro-en"
        folder.mkdir(parents=True)
        files = []
        for n in (1, 2):
            p = folder / f"{n:02d}.mp3"
            p.write_bytes(f"audio {n}".encode())
            files.append({"file": p.name, "sha256": pro.base.sha256(p), "seconds": 60,
                          "uploaded": False})
        self.write_state({"language": "en", "minutes": minutes, "files": files})

    def state_file(self):
        return self.data / "voice" / "pro-en.json"

    def state(self):
        return json.loads(self.state_file().read_text(encoding="utf-8"))

    def write_state(self, state):
        self.state_file().write_text(json.dumps(state), encoding="utf-8")


class CreateTests(Base):
    def test_short_audio_never_uses_the_slot(self):
        self.prepared(minutes=20.1)
        code, out = self.run_cmd("create", "--own-voice", "--yes")
        self.assertEqual((code, out["status"]), (2, "short"))
        self.assertEqual(self.client.created, [])

    def test_needs_own_voice_then_yes_then_uploads_once(self):
        self.prepared()
        self.assertEqual(self.run_cmd("create", "--yes")[1]["status"], "ask")
        self.assertEqual(self.run_cmd("create", "--own-voice")[1]["status"], "confirm")
        self.assertEqual(self.client.created, [])
        for _ in range(2):  # the second run must not create or upload anything again
            code, out = self.run_cmd("create", "--own-voice", "--yes")
            self.assertEqual((code, out["voice_id"]), (0, "PVC1"))
        self.assertEqual(len(self.client.created), 1)
        self.assertEqual([names for _, names in self.client.uploads], [["01.mp3"], ["02.mp3"]])
        self.assertIn("ELEVENLABS_VOICE_ID_EN=INSTANT", self.env.read_text(encoding="utf-8"))

    def test_lost_create_answer_never_makes_a_second_voice(self):
        self.prepared()
        self.client.create_error = ElevenLabsError("network error")
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[0], 1)
        self.client.create_error = None
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[1]["status"], "ask")
        self.assertEqual(self.client.created, [])

    def test_refused_create_can_be_tried_again(self):
        self.prepared()
        self.client.create_error = rejected()
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[0], 1)
        self.client.create_error = None
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[0], 0)
        self.assertEqual(len(self.client.created), 1)

    def test_lost_upload_answer_is_not_repeated(self):
        self.prepared()
        self.client.upload_error = ElevenLabsError("network error")
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[0], 1)
        self.client.upload_error = None
        out = self.run_cmd("create", "--own-voice", "--yes")[1]
        self.assertEqual((out["status"], out["files"]), ("ask", ["02.mp3"]))
        self.assertEqual(len(self.client.uploads), 1)

    def test_refused_upload_continues_with_the_missing_file(self):
        self.prepared()
        self.client.upload_error = rejected()
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[0], 1)
        self.client.upload_error = None
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[0], 0)
        self.assertEqual(len(self.client.created), 1)
        self.assertEqual([names for _, names in self.client.uploads], [["01.mp3"], ["02.mp3"]])

    def test_changed_file_or_wrong_plan_stops(self):
        self.prepared()
        self.client.pvc_allowed = False
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[1]["status"], "fix")
        self.client.pvc_allowed = True
        (self.data / "voice" / "pro-en" / "01.mp3").write_bytes(b"other audio")
        self.assertEqual(self.run_cmd("create", "--own-voice", "--yes")[1]["status"], "fix")
        self.assertEqual(self.client.created, [])


class TrainAndUseTests(Base):
    def setUp(self):
        super().setUp()
        self.prepared()
        self.run_cmd("create", "--own-voice", "--yes")

    def test_training_needs_his_verification_and_a_yes(self):
        self.assertEqual(self.run_cmd("train", "--yes")[1]["status"], "ask")
        self.client.verified = True
        self.assertEqual(self.run_cmd("train")[1]["status"], "confirm")
        self.assertEqual(self.client.trained, [])
        self.assertEqual(self.run_cmd("train", "--yes")[0], 0)
        self.assertEqual(self.client.trained, [("PVC1", "eleven_v4")])
        self.client.training = {"eleven_v4": "fine_tuning"}
        self.run_cmd("train", "--yes")
        self.assertEqual(len(self.client.trained), 1)

    def test_allowed_to_train_counts_as_verified(self):
        self.client.can_train = True  # ElevenLabs can leave is_verified false for these voices
        self.assertTrue(self.run_cmd("status")[1]["verified"])
        self.assertEqual(self.run_cmd("train", "--yes")[0], 0)
        self.assertEqual(len(self.client.trained), 1)

    def test_training_needs_every_file_uploaded(self):
        self.client.verified = True
        state = self.state()
        state["files"][1]["uploaded"] = False
        self.write_state(state)
        self.assertEqual(self.run_cmd("train", "--yes")[1]["status"], "fix")
        self.assertEqual(self.client.trained, [])

    def test_current_voice_stays_until_trained_and_approved(self):
        self.assertEqual(self.run_cmd("use", "--yes")[1]["status"], "ask")
        self.client.training = {"eleven_v4": "fine_tuned"}
        self.assertEqual(self.run_cmd("use")[1]["status"], "confirm")
        self.assertIn("ELEVENLABS_VOICE_ID_EN=INSTANT", self.env.read_text(encoding="utf-8"))
        self.assertEqual(self.run_cmd("use", "--yes")[0], 0)
        text = self.env.read_text(encoding="utf-8")
        self.assertIn("ELEVENLABS_VOICE_ID_EN=PVC1", text)
        self.assertIn("ELEVENLABS_VOICE_ID=MAIN", text)
        self.assertEqual(self.state()["previous_voice"]["voice_id"], "INSTANT")


class RequestTests(unittest.TestCase):
    """Creating, uploading and training must be sent once, even when ElevenLabs is busy."""

    def send(self, status):
        client = ElevenLabs("key", retries=3)
        resp = mock.Mock(status_code=status, text="problem")
        resp.json.return_value = {}
        client.session.request = mock.Mock(return_value=resp)
        with mock.patch("common.elevenlabs.time.sleep"), self.assertRaises(ElevenLabsError) as ctx:
            client.create_pvc("name", "en")
        return client.session.request.call_count, getattr(ctx.exception, "rejected", False)

    def test_busy_is_not_retried_and_may_have_worked(self):
        self.assertEqual(self.send(503), (1, False))

    def test_clear_refusals_are_marked(self):
        for status in (401, 403, 422, 429):
            self.assertEqual(self.send(status), (1, True), status)


@unittest.skipUnless(ffmpeg.which("ffmpeg"), "ffmpeg missing")
class PrepareTests(Base):
    def test_levels_files_without_cutting_and_reports_short(self):
        src = self.data / "my rec.m4a"
        ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=300:duration=200", "-af", "volume=-15dB",
                    "-ac", "2", "-c:a", "aac", src])
        code, out = self.run_cmd("prepare", str(src))
        self.assertEqual((code, out["status"]), (2, "short"))
        f = out["files"][0]
        self.assertAlmostEqual(f["seconds"], 200, delta=1)  # longer than the 170 s instant limit
        self.assertAlmostEqual(f["mean_db"], pro.TARGET_DB, delta=1.0)
        self.assertEqual(self.run_cmd("prepare", str(src), str(src))[1]["status"], "fix")


if __name__ == "__main__":
    unittest.main()
