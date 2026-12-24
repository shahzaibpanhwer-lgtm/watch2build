# When something does not work

## The link could not be downloaded (exit 4)

1. Tell the user the reason from `error` in one sentence. Do not run it again, unless the reason was a short network fault.
2. Ask for the best route that works in this app, in this order:
   1. The video file: attach it, or give its path.
   2. If the result has `allow_in_network_settings`: in a cloud session the user can allow that host in the network settings of the environment, then try once more.
   3. Another public link to the same video.
   4. A `.vidsense.zip` made on a computer: there, run the skill on the video and ask Claude to "export it".
   5. The transcript as text (YouTube: "Show transcript" under the video) and screenshots of the important moments.
3. With only a transcript and screenshots you can still answer, but say it first: "I worked from the transcript and your screenshots, not from the video." Then nothing is `verified`, and what was only shown is unknown.

Never use the user's browser cookies by yourself. If the user gives a cookie file for a video of their own, use `--cookies <file>`.

YouTube needs `www.youtube.com` and `*.googlevideo.com`. Even when both are allowed, YouTube can refuse cloud computers, as in the Claude apps. Then the link usually has to be opened in Claude Code on the user's own computer, or the file attached.

## The app does not accept the video

Uploads are limited to 500 MB per file in the Claude apps, and some apps may refuse video files. Use the same order as above. A shorter or smaller copy of the video also works.

## No speech

- `none`: there is no voice in the video. That is a result, not a fault. Work from the pictures.
- `unavailable`: there is sound, but it could not be transcribed here. See step 3 in `SKILL.md`. Until then, say that the speech was not used.
- Many `UNCERTAIN` lines: noisy sound. Rely on the screen. Tell the user.
- Wrong language, or Urdu and Hindi mixed up: run again with `--languages ur,en` or `hi,en`.
- Urdu and Hindi: about 1 word in 3 is wrong with the `small` model, 1 in 4 or 5 with `turbo`.

## No screen text

Without Tesseract, code is not tracked and nothing can be called `verified`. Open the pictures yourself.

## Computer with little memory

Use `VS get-model base` and `--speech-model base`. Process a part with `--start` and `--end`.

## An imported index

It has no video, so `zoom` does not work. The saved pictures, search and code still do. If the user has the video too, run it here once, and closer looks work again.

## Damaged file

`run` says in one sentence what is wrong. Ask for another copy.
