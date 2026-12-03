# Professional voice (PVC)

`PRO` means: `python "${CLAUDE_PLUGIN_ROOT}/skills/voice/scripts/pro.py"` (or `py -3`).
Every command takes `--for-lang en --data-dir "${CLAUDE_PLUGIN_DATA}"`. Exit code 2 = ask him.
The voice he uses now stays in use until step 6.

1. **Prepare:** `PRO prepare ... "<file>" ["<file2>" ...]`. Nothing is uploaded. `short` = under
   30 minutes: ask him to record more and stop. Never add `--allow-short` (only Hassam decides).
   Someone must listen to the files: only his voice, only this language, no music or noise.
   Don't add parts of videos that have music: the voice learns the music too.
2. **Create:** explain that his plan may have only one Professional slot and that the accent
   can't be changed later. Ask him to confirm it is his own voice and he agrees. Then
   `PRO create ... --own-voice`, and with `--yes` after his OK. If it stops half-way, run it
   again: it continues. If it says an earlier create or upload stopped without an answer, **do
   not repeat it**: look in elevenlabs.io -> Voices and ask Hassam.
3. **Verify (only he can; limited attempts, so read slowly and exactly):** on a computer, elevenlabs.io -> Voices -> My Voices -> click the
   **tick icon** next to this draft voice (not Play: an untrained voice has no preview). If there
   is no tick: three dots (More actions) -> Edit voice. Allow the microphone. He reads each line
   once, then presses Stop, with the same phone or microphone. He can delete the voice any time before he starts this.
4. **Train:** `PRO status ...` must show `verified: true`. Training may already have started or
   finished on its own: if `eleven_v4` is `fine_tuned`, go to step 5. Otherwise `PRO train ... --yes` after his OK
   (about 3-24 hours). Check with `PRO status`; `fine_tuned` means ready.
5. **Samples:** with `voice.py sample --lang en --voice <voice_id> --tag <name>` make 2-3 samples,
   all with the same longer `--text` (about 20 seconds: a 6-second sample was too short to judge
   the accent). Try `--clone-strength 0`, `0.5` and `1` on eleven_v4, and eleven_multilingual_v2
   (he chose v4 at 0.5, "Accent 1", from full videos: v4 at 0% sounded American). Show the credit cost, then add `--yes` after
   his OK. Only use models that `status` shows as trained. Name the files 1, 2, 3 and send them
   as documents, so he can say which one he means.
6. **Switch:** only after he picks one: `PRO use ... --model <model> --yes`. If he picked a v4 clone
   strength (other models don't use it), also
   save it as `ELEVENLABS_CLONE_STRENGTH_EN` in his settings file. The old voice is written down
   in `voice/pro-en.json`, so you can switch back. Never delete the old voice.
