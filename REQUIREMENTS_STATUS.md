# Requirements status

Updated after M4, 23 December 2026. **M0 is not finished**: the app tests in `docs/M0_TEST_GUIDE.md` are still to be run.

Run the tests with `python3 tests/run.py`. Download tests are skipped when yt-dlp is not installed, and voice tests when faster-whisper is not. Real speech tests need `VIDSENSE_TEST_SPEECH` (see `tests/test_m2.py`).

## Owner-approved changes to the SRS

- **FR-18:** no more than 60 seconds between sampled frames. The "5% of the video" allowance is removed.
- **Scope:** "build the feature" stays out of v1.
- **Name:** `vidsense`.
- **PRV-04:** downloads are kept 24 hours for closer looks, then deleted at the next command.

## Changes made while building, for the owner to confirm

- **Contact sheets** are at most 1,568 tokens (about 1452 x 816), so older models do not shrink them. Long videos switch to 4 x 4 when 3 x 3 cannot cover them.
- **Image budget:** a run uses up to 75%, so follow-up zooms have room.
- **Gap marker:** `// [not visible in video] lines 4-9` in languages that use `//`, `#` elsewhere, with the line numbers when known.
- **Who gives the `verified` label:** the script, never Claude. It needs two matching readings (Tesseract and Claude), or a second look at each line where they differ.
- **`verified` covers the lines shown.** Whether a file goes on past the last line, and which lines were last seen before an edit, is reported separately.
- **numpy** is required for comparing frames.

## Support table (tested facts only)

| App | Skill installs | Scripts run | Video reaches scripts | Claude sees the frame |
|---|---|---|---|---|
| Claude Code, cloud session | not tested | pass | not tested as an upload | pass |
| Claude Code, own computer | not tested | not tested | not tested | not tested |
| Web chat | not tested | not tested | not tested | not tested |
| Desktop chat | not tested | not tested | not tested | not tested |
| iOS | not tested | not tested | not tested | not tested |
| Android | not tested | not tested | not tested | not tested |

## Speech measurements (2 CPU cores, FLEURS read-speech clips)

Whole run of 7 joined clips per language, with the right language in effect:

| Model | Urdu words wrong | Hindi words wrong | Time per second of video | Peak memory | Download |
|---|---|---|---|---|---|
| `small` (default) | 36% | 42% | 0.6 to 0.8 s | 1.1 GB | 486 MB |
| `turbo` (optional) | 22% | 23% | 1.1 to 1.3 s | 2.7 GB | 1.6 GB |

One real recording from the owner (33 s, Urdu with English technical words, one speaker, a script written for this test):

| Technical words | `small` | `turbo` |
|---|---|---|
| `npm install` | wrong (`npmstrol`) | right |
| `express`, `server.js`, port 3000, port already in use, localhost 3000 | right | right |

- Both models misheard the greeting and one short word near the end. Neither was flagged, so flags alone do not catch every mistake.
- For Urdu and Hindi, the model gets one example sentence that mixes scripts, so English terms come out in English letters. Text that repeats the example is dropped.
- English with `small`: about 5% wrong. `medium` was tested too and dropped: similar speed to `turbo`, worse results.
- `small` labelled all 7 Urdu clips as Hindi. `turbo` got all 5 Urdu clips that were measured right.
- These are small samples of people reading aloud, not mixed-language tutorials.

## Viewing measurements (2 CPU cores)

| Measure | Result |
|---|---|
| 10-minute 1080p generated film, whole run without speech | 48 to 51 s (target for the scan alone: under 120 s) |
| Peak memory | about 0.6 GB |
| Text changes caught in that film, beside a moving picture | 150 of 150 |
| Longest single call with a 20 s budget | 21 s |

## Code measurements (generated editor screens, 1080p H.264, 14 to 20 px fonts)

| Measure | Result |
|---|---|
| Blind test: a separate agent that had not seen the code read 4 files (5,645 characters) from the crops | 100% right, before any second look (target: 98% in `verified` blocks) |
| Tesseract alone, 12 screens | 98% to 99% of characters right; every line found on 12 of 12; indentation exact on 10 of 12 |
| One-character mistakes planted in a reading | 150 of 150 caught by the comparison |
| Lines sent for a second look although Claude was right | 31 of 196, mostly joined symbols such as `=>` |
| Reading time on 2 cores | 0.4 s per sparse picture, about 1.2 s per full page of code; at most 400 pictures per video |

- Real recordings, 720p, zoomed editors and other fonts are not measured yet.
- The code shown is ordinary code. Unusual code may be harder to read.

## Links

| Link | Result |
|---|---|
| Two public MP4 links on Hugging Face | pass: downloaded and processed |
| YouTube from this cloud session | not working: it sometimes asks for a bot check, and the video servers (`googlevideo.com`) are not allowed by this environment |
| YouTube from the owner's computer | not tested |

| Test | Result |
|---|---|
| T1 silent | pass: 0 segments |
| T2 music | pass on generated music and noise; real recorded music and singing not tested |
| T6 Urdu + English | pass with `turbo` on one real recording of 33 s; `small` gets `npm install` wrong. One speaker only |
| T7 Hindi + English | partial: passes when the language changes at a pause; mixing inside a sentence needs a real clip |
| T3 slides, one word different | pass: 8 of 8 |
| T4 small font (14 px at 1080p), dark and light | pass on generated screens |
| T5 file scrolled and edited | pass: 2 files kept apart, 1 edit found at the right moment, unseen lines 26-30 stay marked |
| T8 hour-long lecture | pass for viewing: 7 of 7 planted slides on the sheets, on `low` and `normal`. Spoken facts and answers are tested in M5 |
| T9 error under 1 second | pass at 0.8, 0.5 and 0.35 s. Under 0.25 s it can be missed |

## Requirements

| ID | Status | Notes |
|---|---|---|
| PR-01 | done | One folder, `skills/vidsense`; the ZIP is built from it |
| PR-02 | done | `build_zip.py` refuses other keys; tested |
| PR-03 | done | Tested from an unrelated folder with a space in its name |
| PR-04 | done | `doctor.py`. Tested on Linux only; macOS and Windows code is untested |
| PR-05 | partial | Every stage, download and the model download stop on budget and resume. Hashing a file and the loudness check used without a model are not interruptible |
| PR-06 | done | Measured on 2 cores, under 4 GB |
| PR-07 | done | One sentence, asks for the file, names a site the environment does not allow, stops after 3 attempts without progress |
| PR-08 | not started |  |
| PR-09 | not started |  |
| PR-10 | partial | `doctor` names missing features; answers come in M5 |
| FR-01 | partial | Files and URLs work. `.vidsense.zip` import comes in M5. No download from a real video site has succeeded yet |
| FR-02 | done | T13 passes: corrupt, cut-off, audio-only and silent files. Checked by content |
| FR-03 | done | T12 passes. Rotation, variable frame rate, spaces, quotes and Unicode tested |
| FR-04 | partial | Question and time range work. Modes come in M5 |
| FR-05 | done | Order tested. Captions were tested on a local page, not a real video site |
| FR-06 | done | Tracks in another language, translated tracks and tracks where the spoken language is unknown are not used, and a note says so |
| FR-07 | partial | Per window of up to 25 s, split at pauses. One of Hindi or Urdu is kept per video. English words inside Urdu sentences work on one real recording; Hindi not tested |
| FR-08 | partial | Never translated. Answer language comes in M5 |
| FR-09 | done | Silero voice detection first; without it, only total silence is recognised |
| FR-10 | partial | Confidence and flags stored. The rule that flagged text cannot support a claim alone comes in M5 |
| FR-11 | done | Package names and names like `useState` seen on screen within 60 s. The original text stays; `fixes` lists what was heard and what was shown |
| FR-12 | done | 4 looks per second over the whole range: scene, text and even samples |
| FR-13 | done | 3 x 3 with the time drawn on each picture |
| FR-14 | done | The topic is a quote from the speech plus key terms; Claude writes the final wording |
| FR-15 | done | Also editor, terminal and errors on screen |
| FR-16 | done | T3 passes. Compared in 8 x 8 cells of a half-size 1080p frame |
| FR-17 | done | Full-size frames by importance; every chapter gets one first |
| FR-18 | done | Maximum 60 s; gaps are listed and give exit code 6 |
| FR-19 | partial | `zoom` works and stops at the budget. The 3-round rule goes in SKILL.md (M5) |
| FR-20 | done | Crops come from the source; nothing Claude sees is enlarged. Text is enlarged only for Tesseract |
| FR-21 | done | Editor, terminal, browser, slide, diagram and picture, tested on one generated example of each. Editor and terminal frames are cropped |
| FR-22 | done | Line numbers, columns and indentation are kept. Joined symbols such as `!==` are often misread, so Claude's reading decides |
| FR-23 | partial | The script refuses code that was not compared with a crop reading. The instruction to look comes with SKILL.md (M5) |
| FR-24 | done | T5 passes. Edits made off screen are reported as notes |
| FR-25 | done | Filled, missing or moved gaps are refused |
| FR-26 | done | Python and JSON, and JavaScript when Node is present. Parsed only, never run |
| FR-27 | not started |  |
| FR-28 | not started |  |
| FR-29 | not started |  |
| FR-30 | done | Folder name is the first 16 characters of the SHA-256; the full hash, platform ID and title are in the manifest |
| FR-31 | done | Stage engine tested with fake stages; real stages arrive in M2 to M4 |
| FR-32 | not started |  |
| FR-33 | not started |  |
| FR-34 | done | `list`, `delete <id>`, `delete --all` |
| NFR-01 | done | About 50 s for a 10-minute 1080p H.264 film. Real footage, 4K and other codecs not measured |
| NFR-02 | partial | `small` meets it (0.6 to 0.8). `turbo` does not (1.1 to 1.3), so it is optional |
| NFR-03 | not started |  |
| NFR-04 | done | 0.6 GB viewing, 1.0 GB `small`, 2.7 GB `turbo` |
| NFR-05 | partial | Resume tested step by step; a 1-hour generated video tested, 2 hours not yet |
| SEC-01 | partial | Rule is in SKILL.md; T10 not run |
| SEC-02 | done | No shell use; a test scans every script |
| SEC-03 | done | Every yt-dlp connection goes through a local checking proxy, redirects included. Limit: behind another proxy that resolves names itself, only the name and literal addresses can be checked |
| SEC-04 | done | yt-dlp config files and browser cookies are off. A supplied cookie file is copied, never changed |
| SEC-05 | not started |  |
| SEC-06 | done | Packages pinned; models pinned by revision and SHA-256. Nothing is installed or downloaded without its own command. SKILL.md must tell Claude to ask first (M5) |
| PRV-01 | done | Speech, viewing and screen reading all run locally |
| PRV-02 | not started |  |
| PRV-03 | not started |  |
| PRV-04 | done | Kept 24 hours by owner decision, `--keep-video` keeps longer. A user's file is never deleted |
| PRV-05 | partial | No telemetry. `doctor` sends an empty request to 3 hosts; `--offline` skips it |
| SK-01 | partial | SKILL.md is short; `references/` comes in M5 |
| SK-02 | partial | Temporary M0 description; the SRS text returns in M5 when it is true |
| SK-03 | not started |  |
| SK-04 | not started |  |
| SK-05 | not started |  |
| TST-01 | not started |  |
| TST-02 | done | Tests use generated clips and no network |
| TST-03 | partial | Claude Code cloud: scripts pass. All other apps: waiting for owner tests |
