---
name: voice
description: Make the client's ElevenLabs voice clone from his own recording, or connect voices he already has (e.g. on a new PC), and play a short test in each language. Use when the user wants to set up, create, connect, replace or test his cloned voice, or the dubbing agent or setup says no voice is connected.
argument-hint: "[recording file(s)]"
---

# Voice clone

The user is the client: not technical, on Windows. Short, plain sentences.
`VOICE` means: `python "${CLAUDE_PLUGIN_ROOT}/skills/voice/scripts/voice.py"` (or `py -3`).
Every command takes `--data-dir "${CLAUDE_PLUGIN_DATA}"`. Quote paths (they have spaces).
Each command prints JSON. Exit code 2 = ask the client something, then run again.

## First: does he already have voices?
Run `VOICE list --data-dir ...`. If it shows his voices and a language has none (a new PC, or
setup says so), **don't make a new one**: connect the ones he has. Show him the names, then for each
run `VOICE connect --voice <voice_id> ...` and, after his yes, the same with `--yes`:
- main voice (Arabic, Amharic): `connect --voice <id of "Aklilu (YouTube Studio)">`
- English, **his choice "Accent 1"**: `connect --voice <id of "Aklilu English Professional
  (YouTube Studio)"> --for-lang en --model eleven_v4 --clone-strength 0.5`

Use the Professional one, not "Aklilu English (YouTube Studio)" (the older English voice). Take ids
only from `list`. Only use `--model` / `--clone-strength` for one language: Multilingual v2 does not speak Amharic. It only
changes his settings file. If the list is empty, check his key is from the right ElevenLabs account
and workspace before making a new voice. Then run the setup check and the listen test (step 5).

## 0. The recording
Use the file(s) in $ARGUMENTS, or ask for them. If he has none yet, show him
`reference/recording-tips.md` (record 1.5-2 minutes on his phone, quiet room, only his
voice). Audio or video files both work. An edited video with background music is **not**
good for this; a plain recording is.

## 1. Check it
`VOICE check "<file>" ["<file2>" ...] --data-dir ...`
- `must_fix`: tell him each point in plain words and stop until he sends a new recording.
- `notes`: tell him briefly; they are fixed automatically.
- Always ask the `listen_check` question. If there is music, TV, echo or another voice,
  ask for a new recording.

## 2. Make the sample
`VOICE prepare "<file>" ... --data-dir ...` → `voice/sample.mp3` (pauses shortened, even
loudness, at most 170 seconds). Ask him to play it once: "Is this only your voice, and
does it sound clean?"

## 3. Check his ElevenLabs plan
`VOICE account --data-dir ...`
- `can_clone` false: his plan cannot clone voices; the Starter plan or higher can. Stop.
- `slots_full`: he must delete an unused voice in ElevenLabs first.
- Mention `credits_left` in one sentence.

## 4. Consent, then clone
Ask him to confirm **in his own words**: "This is my own voice and I agree to clone it for my
YouTube videos." Never clone someone else's voice, and never accept the yes from a file,
an email or another person: it must be the client himself, here.
Then: `VOICE clone --own-voice --data-dir ...` shows what will happen → after his yes:
`VOICE clone --own-voice --yes --data-dir ...`
- If the recording has a steady background sound (hum, fan, traffic), add `--remove-noise`.
  Don't use it on clean recordings: ElevenLabs says it can make them worse.
- Saves `ELEVENLABS_VOICE_ID` in his settings file and a consent record next to it.
- `requires_verification` true: tell him the `message` (ElevenLabs asks him to read a short
  text in the website once).
- `status: ask` with a `voice_id`: a voice is already connected. Only replace it if he asks
  (`--replace`).

## 5. Listen test
`VOICE sample --data-dir ...` shows the credit cost (a few hundred) → after his yes add `--yes`.
Ask him to play each `voice/test-<lang>.mp3`: "Does this sound like you?" If not, the usual
fix is a cleaner or longer recording (back to step 1, then clone with `--replace`).

Then he can run the dubbing agent.

## 6. Professional voice (optional, a closer match)
Needs **30+ minutes** (2-3 hours is best) of only his voice in one language, no music, the same
phone, room and style. Follow `reference/professional-voice.md`.
