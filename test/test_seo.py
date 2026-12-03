"""Tests for Agent 5 (translated titles & descriptions). Run: python -m unittest discover -s test -v"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "skills" / "seo" / "scripts"))

from common import ffmpeg  # noqa: E402
import seo  # noqa: E402

LINKS = {"Website": "https://aklilu.co"}
GOOD = {"language": "en", "title": "How to start a small business",
        "description": "Short promise.\n\nWebsite: https://aklilu.co\n\n#Tigrinya #Business #Aklilu",
        "tags": ["business", "Tigrinya"]}


class ValidateTests(unittest.TestCase):
    def test_good_metadata_passes(self):
        errors, warnings = seo.validate(GOOD, "en", LINKS)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_youtube_limits(self):
        bad = dict(GOOD, title="x" * 101)
        self.assertTrue(any("max 100" in e for e in seo.validate(bad, "en", LINKS)[0]))
        bad = dict(GOOD, title="Money <tips>")
        self.assertTrue(any("< or >" in e for e in seo.validate(bad, "en", LINKS)[0]))
        bad = dict(GOOD, description=GOOD["description"] + " " + " ".join(f"#t{i}" for i in range(16)))
        self.assertTrue(any("hashtags" in e for e in seo.validate(bad, "en", LINKS)[0]))
        bad = dict(GOOD, description="x" * 5001)
        self.assertTrue(any("max 5000" in e for e in seo.validate(bad, "en", LINKS)[0]))
        bad = dict(GOOD, tags=["t" * 60] * 10)
        self.assertTrue(any("tags" in e for e in seo.validate(bad, "en", LINKS)[0]))

    def test_missing_link_and_long_title_warn(self):
        meta = dict(GOOD, title="y" * 80, description="No links here.")
        errors, warnings = seo.validate(meta, "en", LINKS)
        self.assertEqual(errors, [])
        self.assertTrue(any("link missing" in w for w in warnings))
        self.assertTrue(any("under 70" in w for w in warnings))

    def test_geez_hashtags_counted(self):
        self.assertEqual(len(seo.HASHTAG.findall("#ንግዲ #Tigrinya")), 2)


@unittest.skipUnless(ffmpeg.which("ffprobe"), "ffprobe missing")
class FlowTests(unittest.TestCase):
    def test_prepare_check_export(self):
        with tempfile.TemporaryDirectory(prefix="seo test ") as tmp:
            folder = Path(tmp) / "Video With Spaces"
            folder.mkdir()
            os.environ["YOUTUBE_STUDIO_ENV"] = str(Path(tmp) / "none.env")
            os.environ["TARGET_LANGUAGES"] = "en"
            os.environ["LINK_WEBSITE"] = "https://aklilu.co"
            try:
                tokens = [{"text": "ሰላም።", "start": 0.2, "end": 0.8, "type": "word"}]
                (folder / "scribe.json").write_text(json.dumps({"words": tokens}, ensure_ascii=False), encoding="utf-8")
                ffmpeg.run(["-f", "lavfi", "-i", "color=c=black:s=320x240:d=2", "-c:v", "libx264",
                            "-preset", "ultrafast", folder / "video.mp4"])
                self.assertEqual(seo.main(["prepare", str(folder), "--data-dir", str(Path(tmp) / "data")]), 0)
                self.assertEqual(seo.main(["check", str(folder)]), 1)          # nothing written yet
                for lang in ("ti", "en"):
                    (folder / "metadata" / f"{lang}.json").write_text(
                        json.dumps(dict(GOOD, language=lang), ensure_ascii=False), encoding="utf-8")
                self.assertEqual(seo.main(["check", str(folder)]), 0)
                self.assertEqual(seo.main(["export", str(folder)]), 0)
                text = (folder / "metadata" / "youtube-studio.txt").read_text(encoding="utf-8")
                self.assertIn("Tigrinya (ti)", text)
                self.assertIn("English (en)", text)
            finally:
                for k in ("YOUTUBE_STUDIO_ENV", "TARGET_LANGUAGES", "LINK_WEBSITE"):
                    os.environ.pop(k, None)


if __name__ == "__main__":
    unittest.main()
