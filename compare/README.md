# Comparison with claude-video

**Result: both gave nearly the same answers. vidsense got 40 of 41 points, claude-video 39 of 41.** vidsense needed about a third less time. The number of tokens was about the same.

Date: 23 December 2026. [claude-video](https://github.com/bradautomates/claude-video) 0.3.2, commit `03ceb42`, against vidsense as it was before M6 (commit `29a58f3`).

## Points

| Video | Questions about | Points | vidsense | claude-video |
|---|---|---|---|---|
| `code.mp4`, 72 s | final code, error, changes, output | 9 | **9** | 8 |
| `slides.mp4`, 90 s, no sound | 5 one-word changes, a question about speech that is not there | 6 | 6 | 6 |
| Fruit on a belt, 61 s | order and number of items | 5 | 5 | 5 |
| `lecture.mp4`, 18 min | facts only said or only shown, times, a trick question | 9 | 9 | 9 |
| Car park, 54 s, silent | what moves and when, what can be heard | 7 | 6 | 6 |
| Voice recording, 33 s, Urdu and English | a command, a file, a port, an error | 5 | 5 | 5 |
| **Total** | | **41** | **40** | **39** |

- **claude-video lost a point in the code:** the video never shows the last two lines of the file. It wrote three lines of its own there, clearly marked as a guess. The rule was that nothing may be made up. vidsense left the end open and said so.
- **Both lost a point in the car park:** neither could say that the sound track is silent.
- Both copied all 53 visible lines of code without a single wrong character.

## Effort

| | vidsense | claude-video |
|---|---|---|
| Time for all six videos | **16 min 25 s** | 24 min 29 s |
| Pictures that Claude opened | **152** | 172 |
| Tokens written by Claude | 39,700 | **35,700** |
| Tokens in the conversations at the end | 324,000 | **311,000** |

## What each one did badly

**claude-video**
- Its standard run kept 1 of 55 pictures for the code, 1 of 60 for the slides and 1 of 100 for the lecture, because it treats slides and code that look alike as duplicates. All slide changes and the error were gone. Claude noticed this and ran it again with `--no-dedup`. It then asked for a picture every 0.1 seconds and compared file sizes to find the changes. A less careful run would have missed them.
- The speech came in blocks of up to 40 seconds, and `npm install express` was wrong in all three attempts. Claude worked it out from the context, and said so.

**vidsense**
- **Movement was hard work.** It had no way to get evenly spaced pictures, so Claude opened 67 single pictures to count the fruit and used up nearly the whole image budget on the car park.
- It gave times up to 1 second late, and called a file `verified` although it stops in the middle of a block.
- The small speech model also got `npm install` wrong. It advised the `turbo` model, which got it right after a download of 1.6 GB.

These problems of vidsense were fixed after this test, in version 0.6.0. The points above are from before the fixes.

**Second look with 0.6.0:** a new Claude session answered the belt and car park questions again and got 12 of 12 points, also the one about silence. It opened 57 pictures instead of 121. We had seen these videos when we made the fixes, so this shows that the fixes work, not that the tool does better on new videos.

## How far you can trust this

- **We made this test, and we make one of the two tools.** The questions and the scoring rules were written before either tool ran, but they cover what vidsense was built for.
- One run for each tool. Another run could differ by a few points, so 40 against 39 is no real difference.
- The answers were scored by the Claude session that builds vidsense, and it knew which answers came from which tool.
- Four of the six videos were made for tests or are short. The owner's voice recording is private, so that part cannot be repeated.
- **claude-video's Gemini engine was not tested.** It needs a Google key. It ran as its own setup recommends without a key: `balanced`, with local WhisperX `small`.
- Both got the same Claude model, the same task text, the same computer (4 processor cores), and both ran at the same time.
- The network here blocks two download servers, so three setup steps of claude-video were done by hand: PyTorch 2.8.0 came from PyPI, the same Whisper `small` files were copied into its cache, and the voice detector was loaded from a copy of its public repository. This changes nothing about its results, but its installation was not compared.

## Repeat it

1. Make the videos. This needs `ffmpeg`, Node, a folder with `tests/data/source/shot.js` in which `npm install highlight.js @fontsource/jetbrains-mono @fontsource/fira-code playwright` was run, and [Piper](https://github.com/OHF-Voice/piper1-gpl) (`pip install piper-tts`) with the voice `en_US-lessac-medium`:

   ```bash
   python3 compare/make_videos.py videos <that folder> en_US-lessac-medium.onnx
   ```

2. Get the two real clips, `fruit-and-vegetable-detection.mp4` and `person-bicycle-car-detection.mp4`, from [intel-iot-devkit/sample-videos](https://github.com/intel-iot-devkit/sample-videos) (CC BY 4.0), commit `5797889`. Give them neutral names, such as `belt.mp4` and `outdoor.mp4`: the original names give answers away.
3. Give each tool its own folder. Start a new Claude session for each with the text of [TASK.md](TASK.md) and the questions of three videos from [questions.json](questions.json) (without the answers).
4. Score with the rules in `questions.json`. For the code:

   ```bash
   python3 compare/score_code.py videos/final_stock.py <the saved stock.py>
   ```

The answers of this run are in [answers](answers).
