# Adding a dubbed audio track in YouTube Studio

YouTube's public API does not offer uploading extra audio tracks (checked when building
this agent; the upload agent re-checks), so the client adds them in YouTube Studio. The
feature is called multi-language audio; if he doesn't see it, his channel may not have it
yet. In that case the track can still be used for a separate dubbed upload.

Steps to show him (Windows, browser):

1. Open **studio.youtube.com** and sign in.
2. Click **Content** on the left, then click the video.
3. On the left, click **Languages** (or **Subtitles**). If the video's language isn't set,
   choose **Tigrinya**.
4. Click **Add language** and choose the language (e.g. English).
5. In that row, under **Dub** (or **Audio**), click **Add**, then choose the file
   `audio/en.mp3` from the video folder.
6. Click **Publish**. Repeat for each language.

The subtitle file for the same language (`subtitles/en.srt`) goes in the **Subtitles**
column of the same row: **Add** > **Upload file** > **With timing**.

YouTube's menus change from time to time. If a label is different, describe what you
see to the client and find the equivalent button together.
