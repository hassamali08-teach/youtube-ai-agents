"""Tests for transcript corrections (transcript-fixes.json). Run: python -m unittest discover -s test"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))

from common import fixes  # noqa: E402
from common.transcript import Sentence, Word  # noqa: E402


def sentence(idx, pairs):
    words = [Word(t, s, e) for t, s, e in pairs]
    return Sentence(idx, words[0].start, words[-1].end, " ".join(w.text for w in words), words)


class RetimeTests(unittest.TestCase):
    def test_one_word_swap_keeps_its_timing(self):
        s = sentence(1, [("ሓሙሽተ", 0.0, 0.4), ("50", 0.5, 0.9), ("ሃገራት", 1.0, 1.5)])
        out = fixes.retime(s.words, "ሓሙሽተ 5 ሃገራት")
        self.assertEqual([(w.text, w.start, w.end) for w in out],
                         [("ሓሙሽተ", 0.0, 0.4), ("5", 0.5, 0.9), ("ሃገራት", 1.0, 1.5)])

    def test_two_words_become_one_over_their_time(self):
        s = sentence(1, [("ኣብ", 0.0, 0.2), ("ክልተሸን", 0.3, 0.8), ("20", 0.9, 1.2), ("ብሪጣንያ", 1.3, 1.9)])
        out = fixes.retime(s.words, "ኣብ 2022 ብሪጣንያ")
        self.assertEqual([w.text for w in out], ["ኣብ", "2022", "ብሪጣንያ"])
        self.assertEqual((out[1].start, out[1].end), (0.3, 1.2))
        self.assertEqual((out[2].start, out[2].end), (1.3, 1.9))

    def test_times_never_go_backwards(self):
        s = sentence(1, [("ሀ", 0.0, 0.3), ("ለ", 0.4, 0.7)])
        out = fixes.retime(s.words, "ሀ ተወሳኺ ቃል ለ")
        for a, b in zip(out, out[1:]):
            self.assertLessEqual(a.start, b.start)
            self.assertLessEqual(b.start, b.end)


class ApplyTests(unittest.TestCase):
    def test_apply_and_load(self):
        with tempfile.TemporaryDirectory(prefix="fixes test ") as tmp:
            path = Path(tmp) / fixes.FIXES_FILE
            path.write_text(json.dumps({"note": "test", "fixes": {"2": "ሓሙሽተ ሃገራት", "9": "ignored",
                                                                   "x": "bad key"}}), encoding="utf-8")
            loaded = fixes.load_fixes(path)
            self.assertEqual(loaded, {2: "ሓሙሽተ ሃገራት", 9: "ignored"})
            s1 = sentence(1, [("ሀ", 0.0, 0.3)])
            s2 = sentence(2, [("50", 1.0, 1.4), ("ሃገራት", 1.5, 2.0)])
            out, done = fixes.apply_fixes([s1, s2], loaded)
            self.assertEqual(done, [2])
            self.assertEqual(out[1].text, "ሓሙሽተ ሃገራት")
            self.assertEqual((out[1].start, out[1].end), (1.0, 2.0))
            self.assertIs(out[0], s1)

    def test_missing_file_means_no_fixes(self):
        self.assertEqual(fixes.load_fixes(Path("does not exist.json")), {})
        self.assertEqual(fixes.load_fixes(None), {})



class ScriptTextTests(unittest.TestCase):
    def test_reads_docx_and_ignores_our_folders(self):
        import zipfile
        sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))
        from common import script_text
        xml = ('<?xml version="1.0" encoding="UTF-8"?>'
               '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
               '<w:p><w:r><w:t>ሓሙሽተ ሃገራት </w:t></w:r><w:r><w:t>ኤሮጳ</w:t></w:r></w:p>'
               '<w:p><w:r><w:t>16 ሕዳር</w:t></w:r></w:p><w:p></w:p></w:body></w:document>')
        with tempfile.TemporaryDirectory(prefix="script test ") as tmp:
            folder = Path(tmp) / "My Video"
            (folder / "subtitles").mkdir(parents=True)
            doc = folder / "ምስጓግ ስደተኛታት.docx"
            with zipfile.ZipFile(doc, "w") as z:
                z.writestr("word/document.xml", xml)
            with zipfile.ZipFile(folder / "subtitles" / "ours.docx", "w") as z:
                z.writestr("word/document.xml", xml)
            (folder / "~$lock.docx").write_bytes(b"x")
            self.assertEqual(script_text.find_scripts(folder), [doc])
            self.assertEqual(script_text.read_script(doc), "ሓሙሽተ ሃገራት ኤሮጳ\n16 ሕዳር")


if __name__ == "__main__":
    unittest.main()
