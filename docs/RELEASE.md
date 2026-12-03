# Releasing a milestone

Use this for every delivery (M1 = 0.2.0, M2 = 0.3.0, M3 = 0.4.0, final = 1.0.0).
Claude Code can do every step marked 🤖; 🛠 steps are Hassam's.

## Before

- [ ] 🤖 All tests pass: `python -m unittest discover -s test` (and the GitHub "tests" check is green)
- [ ] 🤖 `claude plugin validate .` passes
- [ ] 🤖 Every agent of the milestone ran on the client's **real** video (not only the synthetic one),
      outputs checked (frames looked at, audio listened to for dubbing)
- [ ] 🛠 Clean Windows test: new Windows user account → follow the client guide part A → run each
      agent once. Note anything confusing and fix the guide.

## Release

- [ ] 🤖 `python tools/check_release.py --bump 0.2.0` (sets plugin.json + marketplace.json, dates the
      CHANGELOG "Unreleased" section). Review the CHANGELOG lines: plain words, client-readable.
- [ ] 🤖 Commit "Release 0.2.0", tag `v0.2.0`, push (`git push --follow-tags`)
- [ ] 🤖 Tracker sheet: mark the milestone's rows Done; "Milestone handed over to you" Done after the call

## Hand over

- [ ] 🛠 Client updates: `claude plugin marketplace update aklilu-studio` then
      `claude plugin update youtube-studio@aklilu-studio` (guide page 3), restarts Claude
- [ ] 🛠 Short screen-share: run one agent together on his next video

## M1 status (0.2.0) — 2026-12-01

Ready: agents 1-5 + voice, built and run on the client's real video 1: 7 Tigrinya Shorts, subtitles and
titles in ti/en/ar/am, full dubs in en/ar/am, and 7 dubbed Shorts per language. English = his Professional
voice on eleven_v4 at Clone Strength 0.5 ("Accent 1", his choice from the full videos). Guide part 1 (md + PDF, 7 pages) now has step 6,
"Connect your voices". Draft messages: `02-m1-delivered.md`, `03-m2-access-needed.md`.

Before the bump:
- [ ] 👤 He approves the English video, the Shorts in all 3 languages, and the Arabic and Amharic voices
- [ ] Any changes he asks for (give Hassam the credit cost first)
- [ ] 🛠 Clean Windows test (above). Include **step 6**: his voice settings are not part of the plugin,
      so a new PC has none until he connects them
- [ ] 🛠 The subtitle files open correctly in YouTube Studio (nothing published)

Don't block the release, but keep their sheet rows open: the 5 numbers, links, Shorts style, special words.
Then: `python tools/check_release.py --bump 0.2.0`, commit, tag v0.2.0, push.
At handover, on **his** PC: install → setup → connect his voices → setup shows ✅ "Voice for each language".
