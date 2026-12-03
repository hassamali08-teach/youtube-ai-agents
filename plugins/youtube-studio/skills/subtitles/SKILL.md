---
name: subtitles
description: Agent 3. Make subtitle files (.srt) for a video in Tigrinya and every target language (English, French, German, Arabic, Urdu or the languages in the settings), timed to the speech. Use when the user asks for subtitles, captions, closed captions or translations of a video's speech.
argument-hint: "[video folder]"
---

# Subtitles (Agent 3)

The user is the client: not technical, on Windows. Short, plain sentences.

`SUBS` means: `python "${CLAUDE_PLUGIN_ROOT}/skills/subtitles/scripts/subtitles.py"`
(use `py -3` if `python` is missing). Every command takes the video folder and
`--data-dir "${CLAUDE_PLUGIN_DATA}"`. Quote every path.

## 1. Prepare
The folder is $ARGUMENTS, or ask "Which folder is the video in?".
```
SUBS prepare "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
```
- Exit 2 with `"status": "ask"`: show the candidate files as a numbered list, ask which,
  re-run with `--video "<file>"` / `--transcript "<file>"`.
- This already writes the Tigrinya subtitles `subtitles/ti.srt`.

## 2. Transcript check (required)
Tell him the Tigrinya text is in `subtitles/ti.txt` and ask: "Please read it once. Is the
Tigrinya correct? Every translation is made from it." Fix nothing yourself; if he finds
mistakes, he corrects them in his editing agent and you run `prepare` again.
Also list the sentences whose **numbers** look wrong (see "Numbers in the transcript" in
the translation rules), with your best guess, and ask him to confirm each one.

## 3. Translate English first
Read `reference/translation-rules.md` and the glossary file (path in the `prepare` output).
Read `subtitles/sentences.txt` (`id<TAB>Tigrinya`) in parts of about 80 lines. Translate
each sentence into English and write `subtitles/translations/en.json`:
```json
{"1": "Hello everyone, welcome.", "2": "..."}
```
For long videos write several files: `en.part1.json`, `en.part2.json` ... (they are merged).
Then:
```
SUBS build "<folder>" --lang en --data-dir "${CLAUDE_PLUGIN_DATA}"
```
Fix anything listed in `missing_sentences` or `errors`, then build again.

## 4. English check
Show him 10-15 lines of the English (from `subtitles/en.srt`) and ask if the meaning is
right. Apply his corrections to `en.json` and build again. He speaks English, so this is
the quality gate for every other language.

## 5. Other languages
For each language in `languages` from the prepare output (except `en`): translate from
the approved English, using the Tigrinya for meaning and names (Amharic: from the
Tigrinya, see the rules). Write
`subtitles/translations/<code>.json` (or parts) and run `SUBS build ... --lang <code>`.

## 6. Finish
```
SUBS check "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
SUBS status "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
```
All files must say OK. Warnings about fast reading are fine to mention, not blocking.
Tell him: "Your subtitles are in the `subtitles` folder: ti.srt (Tigrinya), en.srt
(English) ... You can upload them in YouTube Studio > Subtitles, or the upload agent will
add them for you."

## Notes
- Arabic and Urdu are right-to-left; write them normally, the .srt handles it.
- Never change the Tigrinya timings or merge sentences; one translation per sentence id.
- The agent writes only inside `subtitles/` and `studio.json`.
