---
name: setup
description: Check that this PC is ready for the YouTube Studio agents (Python, ffmpeg, the Noto Sans Ethiopic font, Python packages, the .env settings file and the ElevenLabs key) and walk the user through fixing anything missing. Use when the user runs setup, installs the plugin for the first time, or an agent fails because a tool, font, package or key is missing.
argument-hint: "[offline]"
---

# YouTube Studio setup

The user is usually the client: not technical, on Windows. Talk in short, plain sentences.
Never ask for a password or for an API key in chat. Keys go into the `.env` file only,
which the user edits in Notepad.

## Paths

- Check script: `${CLAUDE_PLUGIN_ROOT}/skills/setup/scripts/check_setup.py`
- Settings folder (kept across plugin updates): `${CLAUDE_PLUGIN_DATA}`

Always put both paths in double quotes: folders can contain spaces.

## Steps

1. **Find Python.** Run `python --version`. If that fails or opens the Microsoft Store,
   try `py -3 --version`. Use whichever works as `PY` below. If neither works, tell the user:
   1. Open the Start menu, type PowerShell and open it.
   2. Paste `winget install -e --id Python.Python.3.12` and press Enter.
   3. Close and reopen Claude, then run `/youtube-studio:setup` again.
   Then stop.

2. **Run the check:**
   ```
   PY "${CLAUDE_PLUGIN_ROOT}/skills/setup/scripts/check_setup.py" --data-dir "${CLAUDE_PLUGIN_DATA}"
   ```
   Add `--offline` if the user passed `offline` ($ARGUMENTS).

3. **Offer the automatic fixes** (ask first, one question at a time):
   - "Python packages" failed → offer to install them; on yes re-run step 2 with
     `--install-packages`.
   - "Settings file (.env)" not created → offer to create it; on yes re-run with
     `--create-env`. Then tell the user to open it with the Notepad command the script
     printed, paste the ElevenLabs API key after `ELEVENLABS_API_KEY=`, save and close.
     Wait for them to say they are done, then re-run step 2.
   - "new settings from an update" → offer to add them; on yes re-run with `--create-env`
     (it only adds missing lines; his values stay as they are).

4. **Everything else** (ffmpeg, font, Python version, ElevenLabs key/plan) needs the user's
   own hands. Show the script's numbered "How to fix" steps exactly as printed, one problem
   at a time, and re-run the check when they say it's done.

   If "Voice for each language" is not ✅, offer to connect his existing voices now with the
   `voice` skill (its first section). Don't make new voices and don't ask him to copy IDs.

5. **Finish** with a short summary:
   - All ✅ → "Your PC is ready."
   - Only ⚠️ → ready; explain each warning in one line (for example: the voice ID is
     filled in later, once the voice clone is made).
   - Any ❌ left → list what is still missing.

## Notes

- ffmpeg or Python installed just now is only seen after Claude is fully closed and reopened.
- Exit code 0 = nothing blocking, 1 = something must be fixed.
- Do not edit the `.env` file yourself unless the user asks, and never print key values.
