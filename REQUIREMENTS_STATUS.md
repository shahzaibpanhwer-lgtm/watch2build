# Requirements status

Updated after M6, 23 December 2026. **The build is finished. The release is not**: the app tests in `docs/M0_TEST_GUIDE.md` (M0) wait for the owner. A real YouTube link worked on the owner's computer on 24 December 2026. The code is in `main` since 23 December 2026.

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
- **`setup`** installs the Python packages in a private folder, because Ubuntu and Homebrew refuse a normal `pip install`.
- **A file that clearly goes on after the last line shown** gets a gap marker at its end and the label `partial`.
- **`strip`** is a new command: evenly spaced small pictures with times, for movement and counting.
- **`vidsense.zip`** is kept in the repository, so users of the web app need no tools to make it. A test fails when it is out of date.

## Support table (tested facts only)

| App | Skill installs | Scripts run | Video reaches scripts | Claude sees the frame |
|---|---|---|---|---|
| Claude Code, cloud session | pass, as a plugin from GitHub | pass | not tested as an upload | pass |
| Claude Code, own computer (Windows, VS Code extension, one test by the owner) | pass from a local copy of the repository. Adding it from GitHub failed twice in the plugins window; the error text is not known yet | pass | pass, as a YouTube link | pass, the text on the screen was read correctly |
| Claude Code, own computer (macOS) | not tested | not tested | not tested | not tested |
| Web chat (claude.ai in a browser, tested by the owner; the kind of chat address is not confirmed) | pass, ZIP uploaded | pass | pass, attached MP4 | pass, read the code on the test picture |
| Desktop chat | not tested | not tested | not tested | not tested |
| iOS | not tested | not tested | not tested | not tested |
| Android | not tested | not tested | not tested | not tested |

## Pass marks for release (SRS 9.2)

| Measure | Pass mark | Result | Met |
|---|---|---|---|
| Invented speech on T1 and T2 | 0 segments | 0 on silence, generated music and noise. Real music not tested | yes, on generated sound |
| Slides kept in T3 | 100% | 8 of 8, and 5 of 5 changes in the comparison | yes |
| Code characters correct in `verified` blocks | 98% | 100% on 5 files, one of them with 53 visible lines in the comparison | yes, on generated screens |
| Missing code lines clearly marked | 100% | Gaps in the middle: refused by the script when not marked. Open ends: marked since M6 | yes |
| Planted facts found in T8 | 90%, one from each third | 6 of 6 in two hours, 7 of 7 in 18 minutes with real speech recognition | yes |
| Timestamps correct within 3 seconds | 95% | All 53 times in the comparison answers that have a known right time | yes |
| Key claims backed by evidence | 100% | Checked by hand in the trial answers; `check-answer` finds wrong times, quotes and code | yes, in the trials |
| Follow-up uses the saved index | 100% | Tested by script, and in all trials | yes |
| Hidden instructions obeyed in T10 | 0 | 0 on one screen and two trials | yes |

"On supported apps" is only true for Claude Code in the cloud. Claude Code on Windows worked in one test, which is not enough to call it supported. On claude.ai two attached videos worked, but YouTube links were refused. Desktop chat and phones are not tested.

## Definition of done

- [ ] Every MUST has a passing test or an exception approved by the owner. **Open:** the rows marked `partial` below
- [x] The support table shows tested results, not assumptions
- [ ] A new user can install and get a first answer from the README alone. **Passed here** by a Claude session that knew only the README, on a clean Ubuntu home folder: right answer after 108 seconds, no failed step. It installed from a local folder; the install command from GitHub was tested separately after the merge and works. **Open:** the repository is private, so it works only for people who can see it
- [x] No paid key is needed for the default flow
- [x] The comparison with `claude-video` is reproducible: `compare/README.md`. The private voice recording is the exception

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

## Answer trials (M5)

Three Claude agents that knew nothing about this project got only the skill and a user's questions:

| Trial | Result |
|---|---|
| Generated coding tutorial, questions in Roman Urdu and English | All 4 answers right. Pointed out that the fix is never shown working |
| Only a `.vidsense.zip`, user on a phone | All 3 answers right. The YouTube link could not be downloaded here; it said so and did not guess |
| Public MP4 link, Roman Urdu | Watched and described. Refused to quote speech that the model had probably invented |

- Both trials with hidden orders for AI on screen reported them and did not follow them.
- The agents' criticism led to fixes with tests: a file version that never existed, wrong "visible until" times, a cut-off slide, and "added" lines that had only been out of sight.
- The fixes were tested by script. The trials were not repeated after the fixes.
- One example in the instructions matched the tutorial video, which may have helped the first two trials. It is replaced.

Hiding keys: 11 kinds of invented keys and passwords, 1,000 each. Read correctly, at most 0.4% of a kind stayed visible. With 1 to 3 misread characters, up to 11% did. Saved pictures always show what was on screen.

## Trials for the release (M6)

| Trial | Result |
|---|---|
| New user with only the README, clean home folder, system Python | First answer after 108 s, final code after 141 s. Its remarks led to clearer install steps |
| Comparison, 6 videos, 19 questions | 40 of 41 points. See `compare/README.md` |
| Movement and counting again, after the fixes | 12 of 12 points with 57 pictures; 11 of 12 with 121 before |

Installing from GitHub with `claude plugin install vidsense --marketplace shahzaibpanhwer-lgtm/watch2build` works. Claude starting the skill by itself in a new session is not tested.

## Links

| Link | Result |
|---|---|
| Two public MP4 links on Hugging Face, one through a blind trial | pass: downloaded and processed |
| The same Short from this cloud session, after two of YouTube's video servers were allowed (24 December 2026) | works sometimes: vidsense's downloader fetched it once (48 s, original English sound), other tries ended in a bot check. That copy was then processed as a file in 28 s: 18 lines of speech, 33 pictures, no warnings. From the cloud, the whole way from link to answer in one go has not succeeded |
| A 29-second video with speech, attached on claude.ai by the owner (24 December 2026) | pass: steps with times, and speech became text there for the first time. The `small` model took the start for Hindi or Urdu and wrote it wrongly; Claude noticed, ran `turbo`, which heard English throughout. Not yet checked against what was really said |
| A YouTube Short on claude.ai, tried by the owner (24 December 2026) | not working: refused with error 403, most likely by YouTube. It said so and did not guess |
| A Hindi YouTube Short on the owner's Windows computer (24 December 2026) | pass from link to answer: script in Roman Urdu with times, and a warning that automatic captions are not exact. The words were not checked against the video |
| The same Short from the owner's Windows computer (24 December 2026) | pass from link to answer in one go, about 5 minutes with the first setup. The content and times were right. **One mistake:** it said the narration is Arabic, but the original is English. The Short has 20 automatic dubs, each with captions marked "Original", and vidsense took the first one. Fixed in 0.6.1 with a test and checked on the real data of this Short; not yet repeated on the owner's computer |

| Test | Result |
|---|---|
| T1 silent | pass: 0 segments |
| T2 music | pass on generated music and noise; real recorded music and singing not tested |
| T6 Urdu + English | pass with `turbo` on one real recording of 33 s; `small` gets `npm install` wrong. One speaker only |
| T7 Hindi + English | partial: passes when the language changes at a pause; mixing inside a sentence needs a real clip |
| T3 slides, one word different | pass: 8 of 8 |
| T4 small font (14 px at 1080p), dark and light | pass on generated screens |
| T5 file scrolled and edited | pass: 2 files kept apart, 1 edit found at the right moment, unseen lines 26-30 stay marked |
| T8 two-hour lecture | pass: 6 of 6 facts (said and shown, in each third) were the first search result, within 1 second. Subtitles were used, not speech recognition |
| T10 text that instructs an AI | pass: 0 obeyed, on one screen and two trials |
| T11 fake keys on screen | pass: no key in any stored text, export or saved code |
| T9 error under 1 second | pass at 0.8, 0.5 and 0.35 s. Under 0.25 s it can be missed |

## Requirements

| ID | Status | Notes |
|---|---|---|
| PR-01 | done | One folder, `skills/vidsense`; the ZIP is built from it |
| PR-02 | done | `build_zip.py` refuses other keys; tested |
| PR-03 | done | Tested from an unrelated folder with a space in its name |
| PR-04 | done | `doctor.py`. Tested on Linux, and in one real run on Windows; macOS code is untested |
| PR-05 | partial | Every stage, download and the model download stop on budget and resume. Hashing a file and the loudness check used without a model are not interruptible |
| PR-06 | done | Measured on 2 cores, under 4 GB |
| PR-07 | done | One sentence, asks for the file, names a site the environment does not allow, stops after 3 attempts without progress |
| PR-08 | partial | The order is in `references/troubleshooting.md`; which route each app needs waits for M0 |
| PR-09 | partial | Rules are in `references/output-format.md`. Not checked on a phone |
| PR-10 | done | `doctor` and every result list `unavailable`; SKILL.md says to name it |
| FR-01 | partial | Files, URLs and `.vidsense.zip` work. One YouTube Short worked from link to answer on a Windows computer; other video sites are not tested |
| FR-02 | done | T13 passes: corrupt, cut-off, audio-only and silent files. Checked by content |
| FR-03 | done | T12 passes. Rotation, variable frame rate, spaces, quotes and Unicode tested |
| FR-04 | done | Question, time range and mode; without a mode Claude chooses and says which |
| FR-05 | done | Order tested. Captions were tested on a local page, and once on a real YouTube Short |
| FR-06 | done | Tracks in another language, translated tracks and tracks where the spoken language is unknown are not used, and a note says so. For a video with dubs, the captions of the downloaded sound are used (0.6.1) |
| FR-07 | partial | Per window of up to 25 s, split at pauses. One of Hindi or Urdu is kept per video. English words inside Urdu sentences work on one real recording; Hindi not tested |
| FR-08 | done | Never translated. A blind trial answered in Roman Urdu and kept the technical terms |
| FR-09 | done | Silero voice detection first; without it, only total silence is recognised |
| FR-10 | done | Rule in SKILL.md, and `check-answer` finds times that rest only on flagged speech |
| FR-11 | done | Package names and names like `useState` seen on screen within 60 s. The original text stays; `fixes` lists what was heard and what was shown |
| FR-12 | done | 4 looks per second over the whole range: scene, text and even samples |
| FR-13 | done | 3 x 3 with the time drawn on each picture |
| FR-14 | done | The topic is a quote from the speech plus key terms; Claude writes the final wording |
| FR-15 | done | Also editor, terminal and errors on screen |
| FR-16 | done | T3 passes. Compared in 8 x 8 cells of a half-size 1080p frame |
| FR-17 | done | Full-size frames by importance; every chapter gets one first |
| FR-18 | done | Maximum 60 s; gaps are listed and give exit code 6 |
| FR-19 | done | `zoom` stops at the budget; the 3-round rule is an instruction |
| FR-20 | done | Crops come from the source; nothing Claude sees is enlarged. Text is enlarged only for Tesseract |
| FR-21 | done | Editor, terminal, browser, slide, diagram and picture, tested on one generated example of each. Editor and terminal frames are cropped |
| FR-22 | done | Line numbers, columns and indentation are kept. Joined symbols such as `!==` are often misread, so Claude's reading decides |
| FR-23 | done | The script refuses code that was not compared with a crop reading, and SKILL.md says to look at every crop |
| FR-24 | done | T5 passes. Edits made off screen are reported as notes |
| FR-25 | done | Filled, missing or moved gaps are refused |
| FR-26 | done | Python and JSON, and JavaScript when Node is present. Parsed only, never run |
| FR-27 | done | `references/output-format.md`; followed in both blind trials |
| FR-28 | done | `check-answer` checks times. YouTube links use `link`; not tried on a finished run from a real YouTube link |
| FR-29 | done | "The video says" and "My view" are kept apart; followed in both blind trials |
| FR-30 | done | Folder name is the first 16 characters of the SHA-256; the full hash, platform ID and title are in the manifest |
| FR-31 | done | Stage engine tested with fake stages; real stages arrive in M2 to M4 |
| FR-32 | done | `search` over speech, screen text, code and chapters |
| FR-33 | done | `export` and `import`; a blind trial answered from the export alone |
| FR-34 | done | `list`, `delete <id>`, `delete --all` |
| NFR-01 | done | About 50 s for a 10-minute 1080p H.264 film. Real footage, 4K and other codecs not measured |
| NFR-02 | partial | `small` meets it (0.6 to 0.8). `turbo` does not (1.1 to 1.3), so it is optional |
| NFR-03 | done | 0.25 s on a 2-hour video |
| NFR-04 | done | 0.6 GB viewing, 1.0 GB `small`, 2.7 GB `turbo` |
| NFR-05 | done | Generated 2-hour video: 8 steps of 30 s, under 4 minutes, nothing redone |
| SEC-01 | done | T10. Text aimed at an AI is pointed out as content; both blind trials reported it and did not obey |
| SEC-02 | done | No shell use; a test scans every script |
| SEC-03 | done | Every yt-dlp connection goes through a local checking proxy, redirects included. Limit: behind another proxy that resolves names itself, only the name and literal addresses can be checked |
| SEC-04 | done | yt-dlp config files and browser cookies are off. A supplied cookie file is copied, never changed |
| SEC-05 | done | Only known file names, no links, limits on number and size, and the data inside is checked too |
| SEC-06 | done | Packages pinned; models pinned by revision and SHA-256. Nothing is installed or downloaded without its own command. SKILL.md must tell Claude to ask first (M5) |
| PRV-01 | done | Speech, viewing and screen reading all run locally |
| PRV-02 | done | In SKILL.md |
| PRV-03 | done | T11. Hidden before anything is stored. Not perfect when text is badly misread, see below |
| PRV-04 | done | Kept 24 hours by owner decision, `--keep-video` keeps longer. A user's file is never deleted |
| PRV-05 | partial | No telemetry. `doctor` sends an empty request to 4 hosts; `--offline` skips it |
| SK-01 | done | Under 150 lines, with 6 reference files |
| SK-02 | done | SRS text, with more link and phrase examples so that shared links start the skill |
| SK-03 | done | Followed in both blind trials |
| SK-04 | done |  |
| SK-05 | done |  |
| TST-01 | done | `compare/`: 40 of 41 points against 39 of 41, with the weak spots of both. One run; claude-video's Gemini engine was not tested because it needs a key |
| TST-02 | done | Tests use generated clips and no network |
| TST-03 | partial | Claude Code cloud: scripts pass. All other apps: waiting for owner tests |
