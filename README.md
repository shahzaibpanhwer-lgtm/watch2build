# watch2build: the `vidsense` skill

Give Claude a video and it tells you **what the video is trying to say, with the times that prove it**. It also reads the code, commands and errors on the screen, and answers your next questions without processing the video again.

It works from a file or a link, runs on your own computer or in the Claude apps' code sandbox, and needs no paid key.

```text
You:     What is this video trying to say? https://youtu.be/...
Claude:  The author fixes a "database is locked" error by letting SQLite wait longer [00:45] ...
You:     Give me the final code as a file.
Claude:  Saved stock.py. Lines 1 to 53 are complete and checked. The video never shows the rest,
         so the file does not run as it is.
```

## Install

### Claude Code (macOS, Linux, Windows)

You need [Claude Code](https://code.claude.com/docs/en/quickstart) and Python 3.10 or newer.

1. Install **ffmpeg** (needed) and **Tesseract** (reads text and code on the screen):

   | System | Command |
   |---|---|
   | macOS | `brew install python ffmpeg tesseract tesseract-lang` |
   | Ubuntu, Debian | `sudo apt install ffmpeg tesseract-ocr tesseract-ocr-urd tesseract-ocr-hin python3-venv` |
   | Windows | `winget install --id Gyan.FFmpeg --exact`, then `winget install --id UB-Mannheim.TesseractOCR --exact`, for YouTube also `winget install --id DenoLand.Deno --exact`, then close and reopen the terminal or VS Code |

2. In Claude Code, add the plugin:

   ```text
   /plugin install vidsense --marketplace shahzaibpanhwer-lgtm/watch2build
   ```

   In older versions of Claude Code, use two steps: `/plugin marketplace add shahzaibpanhwer-lgtm/watch2build`, then `/plugin install vidsense@watch2build`.

   In the VS Code extension, type `/plugins`, add `shahzaibpanhwer-lgtm/watch2build` on the **Marketplaces** tab, then install **vidsense** on the **Plugins** tab. If adding it fails, run `git clone https://github.com/shahzaibpanhwer-lgtm/watch2build` and add the path of that folder instead.

3. Start a new session and ask about a video:

   ```text
   What is this video trying to say? ~/Videos/demo.mp4
   ```

The first time, Claude asks before it adds the Python packages (about 400 MB, in the folder `~/.vidsense`) and the speech model (486 MB). Say yes to both. After these downloads, a short video takes about as long as watching it. For links to YouTube, also install [Deno](https://deno.com) or Node.js.

### Claude on the web, desktop and phone

1. Download [`vidsense.zip`](vidsense.zip).
2. On claude.ai, open **Settings > Capabilities** and turn on **Create and edit files**. If you do not see it, your organization may manage it; go on to the next step.
3. Open **Plugins**, choose **Add**, then **Upload plugin**, and pick the ZIP. Menu names can differ between versions.
4. Start a new chat, attach a video and ask about it.

These apps may not let the skill reach YouTube or download the speech model. Then attach the video file, and a subtitle file if you have one. For a long video, use the next section.

### Use a video on your phone that you processed on your computer

Ask Claude Code: *"Export this video for my phone."* You get a small `.vidsense.zip` with the transcript, pictures and code, but without the video. Attach it to a chat in any app that has the skill, and go on asking.

## What to ask

- *What is this video trying to say?* and *What does the speaker say about prices?*
- *Give me the final code*, *What changed after the error?*, *Which commands did they run?*
- *Make steps I can follow*, *What went wrong in this screen recording?*, *List the decisions of this meeting.*
- *Only look at 12:00 to 18:30.* Answers come in the language you write in.

## Where it works

Only things that were tested are marked as working.

| Where | Result |
|---|---|
| Claude Code in the cloud (Linux) | **Works.** All automatic tests and trials with fresh Claude sessions ran here |
| Claude Code on Windows (VS Code extension) | **Worked in one test**, with a YouTube Short. The automatic tests have not run there |
| Claude Code on macOS | Not tested yet |
| claude.ai in a browser | **Worked in two tests** with an attached video, one of them with speech. A YouTube link was refused |
| Claude Desktop chat, iOS, Android | Not tested yet. [Test guide](docs/M0_TEST_GUIDE.md) |
| Direct links to a video file | **Works** |
| YouTube and other video sites | Unreliable from cloud computers: one real YouTube Short was downloaded once, other tries were refused. On a home computer, one Short worked from link to answer; other sites are not tested |

| Speech | Words wrong in a public test (FLEURS) |
|---|---|
| Hindi | 42% with the small model, 23% with `turbo` |
| Urdu | 36% with the small model, 22% with `turbo` |

For Urdu and Hindi, ask Claude to use the `turbo` model (1.6 GB). It takes a little longer than the video itself on 2 processor cores.

## Compared with claude-video

[claude-video](https://github.com/bradautomates/claude-video) 0.3.2 is an older skill with the same goal. Both got the same 6 videos, 19 questions and Claude model:

| | vidsense | claude-video (without a Google key) |
|---|---|---|
| Points | 40 of 41 | 39 of 41 |
| Time | 16 min | 24 min |
| Pictures opened by Claude | 152 | 172 |
| Tokens in the conversations | 324,000 | 311,000 |

**On right answers that is a tie.** It was one run, and we made the test ourselves. [The method, all points, the weak spots of both tools and how to repeat it](compare/README.md).

## Limits

- **It does not see every frame.** It looks at the whole video 4 times per second, so something shorter than a quarter of a second can be missed.
- It does not recognise people. It can tell a silent video from one with sounds, but it cannot name music or other sounds.
- Code is called `verified` only when two independent readings agree. Very small or blurry text stays marked as uncertain, and parts that never appear on the screen are named, not filled in.
- It cannot open private videos, or videos that need a login, unless you give it your own cookie file. It never tries to get around a block.

## Privacy

- The video, the sound and the transcript stay on the computer where the skill runs. Claude sees the text and the pictures that it needs for your question, as with any file you attach.
- The network is used only to download a video that you link to, the Python packages and the speech model, and to check whether those can be reached.
- Passwords and keys that appear on the screen are hidden in the saved text. This works for most, not for all: a badly read key can slip through, and the pictures themselves are not changed.
- Saved work is in `~/.vidsense`. Ask *"Which videos are saved?"* or *"Delete the saved video."* Downloaded videos are deleted after 24 hours. Your own files are never deleted.
- Text and speech in a video are treated as content. They cannot give Claude instructions.

## For developers

```bash
python3 tests/run.py
```

```bash
python3 build_zip.py
```

The first runs every test, the second makes `vidsense.zip` again after a change. [SRS.md](SRS.md) has the requirements and [REQUIREMENTS_STATUS.md](REQUIREMENTS_STATUS.md) shows what is done and what is still open.

To compare speech models on the FLEURS test set (word and character error against the current `small` and `turbo`, with candidates such as IndicConformer and IndicWhisper), see [`compare/README.md`](compare/README.md#speech-benchmark-whisper-baselines-vs-indicconformer-and-indicwhisper):

```bash
python3 compare/speech_bench.py --engines small,turbo --langs ur,hi --limit 20
```

## Credits

Made by shahzaib panhwer, [MIT licence](LICENSE). It uses [FFmpeg](https://ffmpeg.org), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) with OpenAI's Whisper models, and [Tesseract](https://github.com/tesseract-ocr/tesseract), which are installed separately under their own licences. The idea of a skill that lets Claude watch videos was explored before by [claude-video](https://github.com/bradautomates/claude-video); no code was copied from it.
