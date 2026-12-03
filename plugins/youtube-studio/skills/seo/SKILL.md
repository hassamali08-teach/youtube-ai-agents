---
name: seo
description: Agent 5 (and later Agent 9). Write the YouTube title and description for a video in Tigrinya and every target language, with the client's links, and check them against YouTube's limits. Use when the user asks for a title, description, translated titles, or text for YouTube Studio.
argument-hint: "[video folder]"
---

# Titles and descriptions (Agent 5)

The user is the client: not technical, on Windows. Short, plain sentences.

`SEO` means: `python "${CLAUDE_PLUGIN_ROOT}/skills/seo/scripts/seo.py"` (or `py -3`).
Every command takes the video folder and `--data-dir "${CLAUDE_PLUGIN_DATA}"`. Quote paths.

## 1. Prepare
The folder is $ARGUMENTS, or ask "Which folder is the video in?".
```
SEO prepare "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
```
Exit 2 (`"status": "ask"`): show the candidates as a numbered list, ask which, re-run with
`--video` / `--transcript`. Note `languages`, `links`, `glossary` and
`english_translation` from the output.

## 2. Understand the video
Read `metadata/transcript.txt` (Tigrinya, with times) in parts of about 150 lines. If
`english_translation` is set (made by the subtitles agent), read that too: it's the
client-approved meaning. Note the main topic, the promise to the viewer and 3-5 key points.

## 3. Tigrinya title + description first
If `editing_agent_description` / `editing_agent_chapters` are set, his editing agent already
wrote them: start from them, keep his chapter times and titles exactly, and only improve
what is missing (links, hashtags). Offer his own title idea as option 1.
Follow `reference/title-rules.md`. Offer the client **3 title options** in Tigrinya, each
with a short English meaning in brackets, and ask which one (or his own). Then write
`metadata/ti.json`:
```json
{"language": "ti", "title": "...", "description": "...", "tags": []}
```
Show him the description and ask for his OK before translating.

## 4. Every other language
For each code in `languages` (except `ti`), write `metadata/<code>.json` with the same
structure: translate the approved title and description (meaning, not word by word),
following the translation rules in the subtitles skill and the glossary. Keep the links
exactly as they are.

## 5. Check and export
```
SEO check "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
SEO export "<folder>" --data-dir "${CLAUDE_PLUGIN_DATA}"
```
Fix every `error` and check again. Warnings: fix "link missing"; long-title warnings are
optional. Tell him: "Your titles and descriptions are ready in every language. For now you
can copy them from `metadata/youtube-studio.txt` into YouTube Studio; the upload agent
will add them for you automatically."

## Notes
- If `links` is empty, tell him once: "Add your links in the settings file so they appear
  in every description" (run `/youtube-studio:setup` to find it).
- Write only inside `metadata/` and `studio.json`.
