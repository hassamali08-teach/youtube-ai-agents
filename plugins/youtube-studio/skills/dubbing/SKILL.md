---
name: dubbing
description: Agent 2. Make a full-length dubbed audio track of a video in each target language (English, Arabic, Amharic or the languages in the settings) in the client's own cloned voice, kept in sync with the video. Use when the user asks for dubbing, voice-over, audio in other languages, or multi-language audio tracks.
argument-hint: "[video folder]"
---

# Dubbing (Agent 2)

The user is the client: not technical, on Windows. Short, plain sentences.
`DUB` means: `python "${CLAUDE_PLUGIN_ROOT}/skills/dubbing/scripts/dubbing.py"` (or `py -3`).
Every command takes the video folder and `--data-dir "${CLAUDE_PLUGIN_DATA}"`. Quote paths.

## 1. Prepare
The folder is $ARGUMENTS, or ask. Run `DUB prepare "<folder>" --data-dir ...`.
- `"status": "ask"`: show the candidate files, ask which, re-run with `--video`/`--transcript`.
- Dubbing speaks the **same translations as the subtitles**. If a language in
  `translated_sentences` is not complete (e.g. `12/48`), run the subtitles skill for it
  first (it includes the transcript check and the English check).
- If `voice_id_set` is false: his voice clone isn't connected yet. Offer to make it now
  with the `voice` skill (needs a 1.5-2 minute recording of his voice), and stop here
  unless Hassam asked for a test with another voice.

## 2. Cost check (always, before any speech)
`estimated_credits` is per language (about 1 credit per character). Tell him in plain
words, e.g. "English uses about 9,000 of your ElevenLabs credits." Only continue after he
says yes.

## 3. For each language, in order (English first)
```
DUB tts "<folder>" --lang en --yes --data-dir ...
DUB fit "<folder>" --lang en --data-dir ...
```
`fit` lists lines whose speech is too long for their time slot. For each one, write a
shorter version in the same language with about `target_characters` characters, keeping
the meaning (drop filler words, use shorter synonyms; never drop facts, names or numbers).
Save them in `dubbing/<lang>/rewrites.json` as `{"12": "shorter text"}`, then run `tts`
(only changed lines are spoken again) and `fit` again. A filler word with almost no time
(e.g. a lone "ዘሎ።") may be left silent with `"12": ""`. Repeat until
`need_shorter_rewrite` is 0, or after two rounds only very short asides are left (his edit
has almost no pauses, so a 1-second slot can't hold even "Listen."). Then:
```
DUB assemble "<folder>" --lang en --data-dir ...
```
(add `--force` if short asides are still listed). `status` must be `ok`: no line starts more
than 0.5 s late (`drift_ok`). Lines in `ran_into_next_pause` are fine.
Flow: pauses are measured on the finished track. `pauses_over_1_5s` should be 0; `long_pauses` says
where each one is. If there are any, look at the line just before and after that time. If `fit` lists `fuller`
lines, rewrite them with more of what he says (same meaning, `target_characters`), then tts + assemble. If `status` is `check`,
shorten the line just before each late one and assemble again.

## 4. Listen check
Ask him to play `audio/en.mp3` together with the video for a minute, at the start, middle
and end: "Does it sound like you, and does it match the video?" Fix lines he points out
(rewrite, tts, assemble).

## 5. Put it on YouTube
Show the steps in `reference/youtube-audio-tracks.md`.

## Notes
- Never speed a line beyond the limit or skip the rewrite step to save time.
- `tts` without `--yes` only reports the cost; it never spends credits.
- The silence at each clip's edges is trimmed on a copy (`dubbing/<lang>/trim/`), with a short fade; the
  paid clips stay. A line that ends mid-sentence is spoken together with the next one (`joined`), so the voice
  never stops in the middle of a thought. Reword a joined line as a whole with a key like `"79-80"`.
- A clip that sounds cut off: `tts ... --redo <id>` speaks it again (costs credits; ask first).
- Outputs: `audio/<lang>.mp3` (final), `dubbing/<lang>/` (working files, can be deleted).
