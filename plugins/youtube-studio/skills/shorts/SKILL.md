---
name: shorts
description: Agent 1. Turn an edited Tigrinya video into 5-10 vertical YouTube Shorts with word-by-word Ge'ez captions. Finds the strongest moments in the transcript, shows them to the user for approval, then renders 1080x1920 Shorts. Use when the user asks for Shorts, clips or reels from a video.
argument-hint: "[video folder]"
---

# Shorts (Agent 1)

The user is the client: not technical, on Windows. Short, plain sentences. Never render
anything before he approves the list (hard rule: approval before anything public).

Script: `${CLAUDE_PLUGIN_ROOT}/skills/shorts/scripts/shorts.py`
Every command takes the video folder and `--data-dir "${CLAUDE_PLUGIN_DATA}"`. Quote all
paths (folders have spaces). Use `python` (or `py -3` if `python` is missing). Below,
`SHORTS` means: `python "${CLAUDE_PLUGIN_ROOT}/skills/shorts/scripts/shorts.py"`.

## 1. Find the video
The folder is $ARGUMENTS, or ask "Which folder is the video in?" (he can paste the path
from File Explorer's address bar).
```
SHORTS prepare "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
```
- Exit 2 with `"status": "ask"`: show him the candidate files as a numbered list, ask
  which one, then run again with `--video "<file>"` and/or `--transcript "<file>"`.
- Show any `warnings` in plain words.

## 2. Transcript check
Ask: "Is the Tigrinya transcript from your editing agent correct? Shorts captions use it
word for word." If he wants to fix it first, stop here.

## 3. Choose the moments
Read `shorts/transcript.txt` (one sentence per line: `index [start-end] text`), in parts
of about 150 lines for long videos. Follow `reference/moment-rules.md`. Write
`shorts/plan.json`:
```json
{"shorts": [{"id": 1, "start_sentence": 12, "end_sentence": 18,
  "title": "...", "hook": "...", "reason": "...",
  "description": "...", "hashtags": ["#Shorts", "#Tigrinya"]}]}
```
Then validate:
```
SHORTS check "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
```
Fix every `ERROR` (usually: too long, so drop a sentence) and run `check` again.

## 4. Approval
Show the table from `check` and ask: "Which Shorts do you want? You can say e.g.
'keep 1, 3, 4', change a title, or make one shorter." Apply changes to plan.json and run
`check` again. Only when he clearly says yes:
```
SHORTS approve "<folder>" --keep 1,3,4 --data-dir "${CLAUDE_PLUGIN_DATA}"
```
(leave out `--keep` to approve all).

## 5. Render
```
SHORTS render "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
```
About 5-10 seconds per Short. If `font_warning` is set, tell him once that installing
Noto Sans Ethiopic (via `/youtube-studio:setup`) gives the final look.

## 6. Check the captions yourself
```
SHORTS preview "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
```
Open every PNG it lists. The Ge'ez caption must be readable letters, not empty boxes, and
not cut off at the edges. If anything is wrong, say so and stop; do not call it done.

## 7. Tell him where they are
"Your Shorts are in the `shorts` folder inside your video folder: short-01.mp4 ...
Titles, descriptions and hashtags are in shorts.json." List each Short with its title.

## 8. Dubbed Shorts (Agent 4), after dubbing
When the dubbing skill has made `audio/<lang>.mp3` and the subtitles skill the
translations, make the same approved Shorts in that language:
1. Add translated titles (and short descriptions) to each Short in `shorts/plan.json`:
   `"titles": {"en": "...", "ar": "..."}, "descriptions": {"en": "..."}` (same rules as the
   Tigrinya titles; keep the meaning). Do not run `check` after this edit.
2. For each language:
   ```
   SHORTS render "<folder>" --lang en --data-dir "${CLAUDE_PLUGIN_DATA}"
   SHORTS preview "<folder>" --lang en --data-dir "${CLAUDE_PLUGIN_DATA}"
   ```
3. Open the previews: captions readable (Arabic right-to-left and joined, Amharic in Ge'ez),
   not cut off. Output: `shorts/<lang>/short-NN.mp4` + `shorts/<lang>/shorts.json`.

## Notes
- Change one Short: edit plan.json, `check`, `approve`, then `render --only 3`.
- Style settings (layout, colours, end text) are in the `.env` file: see
  `reference/style-settings.md`.
- Never touch the editing agent's files; we only write inside `shorts/` and `studio.json`.
