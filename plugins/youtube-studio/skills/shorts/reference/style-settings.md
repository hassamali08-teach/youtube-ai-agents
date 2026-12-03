# Shorts style settings (.env)

All optional; defaults in brackets. Edit the `.env` file in Notepad (run
`/youtube-studio:setup` to see where it is).

| Setting | Meaning |
|---|---|
| `SHORTS_MAX_SECONDS` [60] | Longest Short allowed |
| `SHORTS_LAYOUT` [fit] | `fit` shows the whole wide picture on a blurred background (best for his edits, which have text, photos and panels on screen). `crop` fills the screen, only for plain talking-to-camera videos |
| `SHORTS_CAPTION_COLOR` [FFFFFF] | Caption text colour (hex) |
| `SHORTS_HIGHLIGHT_COLOR` [FFD400] | Colour of the word being spoken (hex) |
| `SHORTS_CTA_TEXT` [empty] | Text shown at the top for the last 2.5 seconds, e.g. `Free course: aklilu.co` |
| `GEEZ_FONT` [auto] | Full path to a font file, only if the automatic choice is wrong |

Captions use Noto Sans Ethiopic when installed, otherwise the Windows fonts Nyala or
Ebrima (both can draw Ge'ez). Captions sit in the lower third, clear of YouTube's buttons.

Output: 1080x1920, H.264 + AAC, `shorts/short-NN.mp4`, with `shorts/shorts.json` holding
title, description, hashtags and timing for each Short (used later by the upload agent).
