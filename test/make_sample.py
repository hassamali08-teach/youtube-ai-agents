"""Make a synthetic test video folder while the client's real video hasn't arrived.

Creates test/sample-video/synthetic/ with:
  - "Edited Video (final).mp4"  1920x1080 test pattern + tone (stands in for the edited video)
  - "transcript scribe.json"    ElevenLabs Scribe-format Tigrinya transcript with word timings

The Tigrinya text is simple placeholder speech written for testing, not the client's words.
Run from anywhere:  python test/make_sample.py [--seconds-scale 1.0]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins" / "youtube-studio" / "scripts"))
from common import ffmpeg  # noqa: E402

OUT = REPO / "test" / "sample-video" / "synthetic"

SENTENCES = [
    "ሰላም ኩልኹም፣ እንቋዕ ብደሓን መጻእኩም።",
    "ሎሚ ብዛዕባ ከመይ ጌርካ ንእሽቶ ንግዲ ትጅምር ክንዛረብ ኢና።",
    "መብዛሕትኦም ሰባት ንግዲ ንምጅማር ብዙሕ ገንዘብ የድሊ ይብሉ።",
    "ግን እዚ ሓቂ ኣይኮነን።",
    "ቀዳማይ ነገር ጸገም ናይ ሰባት ርኸብ።",
    "ጸገም ዘለዎም ሰባት ክንደይ ይኾኑ ሕተት።",
    "ካልኣይ ነገር ንእሽቶ ጀምር።",
    "ብሓደ ዓሚል ጥራይ እውን ክትጅምር ትኽእል ኢኻ።",
    "ሳልሳይ ነገር ካብ ዓማዊልካ ተማሃር።",
    "ንሳቶም እዮም ዝበለጸ መምህራን።",
    "ብዙሓት ሰራሕተኛታት ዋና ናይ ገዛእ ርእሶም ክኾኑ ይደልዩ።",
    "ግን ፍርሒ ደው የብሎም።",
    "ፍርሒ ንቡር እዩ፣ ግን ክትቆጻጸሮ ኣለካ።",
    "ሓደ ስጉምቲ ሎሚ ውሰድ።",
    "ንኣብነት ሓደ ሓሳብ ጽሓፍ።",
    "ድሕሪኡ ምስ ሓሙሽተ ሰባት ተዘራረብ።",
    "እንታይ ይብሉ ስማዕ።",
    "ገንዘብካ ብጥንቃቐ ተጠቐመሉ።",
    "ኩሉ ገንዘብካ ኣብ ሓደ ቦታ ኣይተውዕሎ።",
    "ንግዲ ጽንዓት ይሓትት።",
    "ብዙሓት ኣብ ቀዳማይ ዓመት የቋርጹ።",
    "ንስኻ ግን ቀጽል።",
    "እዚ ቪድዮ እንተ ጠቒሙካ ሰብስክራይብ ግበር።",
    "ኣብ ዝመጽእ ቪድዮ ክንራኸብ ኢና፣ የቐንየለይ።",
]


def build_transcript(rounds: int = 2) -> tuple[dict, float]:
    tokens, texts = [], []
    t = 0.6
    for r in range(rounds):
        for s in SENTENCES:
            words = s.split()
            for i, w in enumerate(words):
                dur = 0.28 + 0.07 * len(w)
                tokens.append({"text": w, "start": round(t, 3), "end": round(t + dur, 3),
                               "type": "word", "speaker_id": "speaker_0", "logprob": -0.1})
                t += dur
                if i < len(words) - 1:
                    tokens.append({"text": " ", "start": round(t, 3), "end": round(t + 0.08, 3),
                                   "type": "spacing", "speaker_id": "speaker_0", "logprob": 0.0})
                    t += 0.08
            texts.append(s)
            t += 0.55  # pause between sentences
    return {"language_code": "tir", "language_probability": 0.97,
            "text": " ".join(texts), "words": tokens}, t + 1.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=2, help="how many times to repeat the script")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    data, seconds = build_transcript(args.rounds)
    (OUT / "transcript scribe.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    video = OUT / "Edited Video (final).mp4"
    ffmpeg.run(["-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=30:duration={seconds:.2f}",
                "-f", "lavfi", "-i", f"sine=frequency=220:sample_rate=44100:duration={seconds:.2f}",
                "-filter:a", "volume=0.15", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", video])
    print(f"Synthetic sample ready ({seconds:.0f}s): {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
