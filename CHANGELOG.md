# Changelog

All releases of the `youtube-studio` plugin. Bump the version in `plugin.json` and
`marketplace.json` for every release.

## Unreleased (goes into 0.2.0 with M1)

Milestone 1: Shorts and languages. Tested on your real Rwanda video.

**Your voice**
- New `/youtube-studio:voice`: makes your AI voice from a 1-2 minute recording (checks and
  cleans it first, asks you to confirm it is your own voice, then plays a short test).
- New PC? Say "connect my existing voices": it finds the voices in your ElevenLabs account and saves
  the right one for each language after your OK. Setup now checks the voice and model for each language.
- A separate voice per language: English can use an English voice made from you speaking
  English, so it keeps your own accent. Arabic and Amharic keep your main voice.
- Your English uses your Professional voice with the sound you chose ("Accent 1").
- Professional voice (optional): prepares 30+ minutes of your speech, won't use your Professional
  slot for less, and keeps your current voice until you approve the new one.

**Dubbing (agent 2)**
- No more sudden stops: a sentence that you split with a pause is spoken in one go, and every line
  fades in and out smoothly. Pauses are measured on the finished audio, so you see where they are.

**Shorts (agents 1 and 4)**
- Finds the 5-10 strongest moments, you approve, then vertical 1080x1920 Shorts with
  word-by-word Tigrinya captions.
- Shows the whole picture, so the text and photos in your edits are never cut off.
- Your logo on every Short (taken from your editing agent's `Logo.png`).
- Sound is brought up to normal phone/YouTube loudness.
- Dubbed Shorts in English, Arabic and Amharic with your voice and translated captions.
  Captions never pile up over the picture, and Arabic punctuation is on the correct side.

**Subtitles (agent 3)**
- Tigrinya, English, Arabic and Amharic subtitle files, max 2 lines, easy to read.
- Lines the transcript up with your edited video automatically (using your editing agent's
  `cuts.json`, read only).
- Finds numbers the speech-to-text got wrong (e.g. "50" for "five"), fixes them from your
  Word script and asks you about the rest. One fix reaches subtitles, Shorts and dubbing.
- Amharic always uses Gregorian month names (never the Ethiopian calendar by mistake).

**Titles and descriptions (agent 5)**
- Builds on the description and chapters your editing agent already writes, adds your links,
  and translates title and description into every language, checked against YouTube's limits.

**Dubbing (agent 2)**
- Your video spoken in English, Arabic and Amharic in your own voice, in sync.
- Always shows the ElevenLabs cost first; nothing is spent without your yes.
- Flows without long stops: short lines are slowed a little, long ones shortened, never faster
  than 1.2x or slower than 0.85x.

**Setup and guide**
- `/youtube-studio:setup` checks Python, ffmpeg, the Ge'ez font, your settings and your
  ElevenLabs key, and adds new settings after updates (your values are kept).
- Guide part 1 (PDF): install, your voice, and every agent step by step.

## 0.1.0 — 2026-11-25 · M0 setup
- Marketplace `aklilu-studio` and plugin `youtube-studio` skeleton.
- Shared helpers in `scripts/common/`: `locate.py` (finds the edited video + ElevenLabs
  Scribe transcript, asks when unsure, writes `studio.json`), `config.py` (.env + language
  list), `ffmpeg.py`, `elevenlabs.py`.
- `/youtube-studio:setup`: checks Python, ffmpeg, Noto Sans Ethiopic, Python packages,
  `.env` keys and the ElevenLabs key, with plain-English Windows fixes.
- `.env.example`, `requirements.txt`, unit tests for locate/config.

## 0.0.0 — project planning
- Project brief (CLAUDE.md), milestones, client requirements and kickoff message created.
