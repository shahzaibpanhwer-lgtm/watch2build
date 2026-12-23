# M0: test the apps by hand

You need two files: `vidsense.zip` (the skill) and `vidsense-test.mp4` (a 6-second clip).

If you installed an earlier `vidsense.zip`, replace it with the new one first.

Menu names can differ slightly between app versions.

## A. Install once, on claude.ai in a browser

1. Open **Settings > Capabilities** and turn on **Code execution and file creation**. On a Team or Enterprise plan, an owner does this.
2. Open **Customize > Skills**, choose **+**, then **Upload a skill**. In some versions this is **Plugins > Add > Upload plugin**.
3. Choose `vidsense.zip` and make sure the skill is turned on.

If the upload is refused, copy the exact error. That is a result too.

## B. Repeat in web, desktop chat, iOS and Android

Skip any you do not have.

1. Check that `vidsense` is in the skill list. On phones and desktop, do not install it again: we are testing whether it appears by itself.
2. Start a **new chat** and attach `vidsense-test.mp4`. On a phone, attach it from **Photos** first. If that fails, try **Files**.
3. Send:

   ```text
   Run the vidsense check on the attached video.
   ```

4. Copy the `VIDSENSE M0 RESULT` block and add the app name, for example "iOS, from Photos".
5. Then send this in the same chat, and copy the answer too:

   ```text
   What is this video trying to say?
   ```

6. If the app refuses the video, copy the exact message or take a screenshot.

## C. Claude Code on your own computer

Install the skill on macOS or Linux, from the folder that holds the ZIP:

```bash
mkdir -p ~/.claude/skills && unzip vidsense.zip -d ~/.claude/skills
```

Or on Windows, in PowerShell:

```powershell
Expand-Archive vidsense.zip "$HOME\.claude\skills"
```

Start a new Claude Code session in the folder that holds the clip and send:

```text
Run the vidsense check on vidsense-test.mp4
```

## What a pass looks like

| Check | Expected |
|---|---|
| Text in the frame | `VIDSENSE TEST` and `K7R4-MX92` |
| Video | 1280x720, about 6 s, audio yes |
| SHA-256 (first 12) | `d2d5d37b1ee8` |

A different SHA-256 with the right text means the app changed the file while uploading. That still works, but we need to know.

Do not tell Claude the expected text before the test, or the test proves nothing.
