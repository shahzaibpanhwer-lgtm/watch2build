# Requirements status

Updated after M2, 23 December 2026. **M0 is not finished**: the app tests in `docs/M0_TEST_GUIDE.md` are still to be run.

Run the tests with `python3 tests/run.py`. Download tests are skipped when yt-dlp is not installed, and voice tests when faster-whisper is not. Real speech tests need `VIDSENSE_TEST_SPEECH` (see `tests/test_m2.py`).

## Owner-approved changes to the SRS

- **FR-18:** no more than 60 seconds between sampled frames. The "5% of the video" allowance is removed.
- **Scope:** "build the feature" stays out of v1.
- **Name:** `vidsense`.

## Support table (tested facts only)

| App | Skill installs | Scripts run | Video reaches scripts | Claude sees the frame |
|---|---|---|---|---|
| Claude Code, cloud session | not tested | pass | not tested as an upload | pass |
| Claude Code, own computer | not tested | not tested | not tested | not tested |
| Web chat | not tested | not tested | not tested | not tested |
| Desktop chat | not tested | not tested | not tested | not tested |
| iOS | not tested | not tested | not tested | not tested |
| Android | not tested | not tested | not tested | not tested |

## M2 measurements (2 CPU cores, `small` model, FLEURS read-speech clips)

| Language | Words wrong | Time per second of speech |
|---|---|---|
| English, 7 clips | about 5% | 0.37 s |
| Urdu, 7 clips, language given | about 35% | not measured end to end |
| Hindi, 7 clips, language given | about 49% | 0.61 s |

- Whisper labelled all 7 Urdu clips as Hindi. Without `--languages`, results say "Hindi or Urdu".
- Peak memory about 1 GB.
- These are small samples of people reading aloud, not mixed-language tutorials.

| Test | Result |
|---|---|
| T1 silent | pass: 0 segments |
| T2 music | pass on generated music and noise; real recorded music and singing not tested |
| T6 Urdu + English | partial: passes when the language changes at a pause; mixing inside a sentence needs a real clip |
| T7 Hindi + English | partial: same as T6 |

## Requirements

| ID | Status | Notes |
|---|---|---|
| PR-01 | done | One folder, `skills/vidsense`; the ZIP is built from it |
| PR-02 | done | `build_zip.py` refuses other keys; tested |
| PR-03 | done | Tested from an unrelated folder with a space in its name |
| PR-04 | done | `doctor.py`. Tested on Linux only; macOS and Windows code is untested |
| PR-05 | partial | Stages, downloads and the model download stop on budget and resume. Hashing a file and the loudness check used without a model are not interruptible |
| PR-06 | partial | Speech measured on 2 cores, about 1 GB; viewing comes in M3 |
| PR-07 | done | One sentence, asks for the file, stops after 3 attempts without progress |
| PR-08 | not started |  |
| PR-09 | not started |  |
| PR-10 | partial | `doctor` names missing features; answers come in M5 |
| FR-01 | partial | Files and URLs work. `.vidsense.zip` import comes in M5. No download from a real video site has succeeded yet |
| FR-02 | done | T13 passes: corrupt, cut-off, audio-only and silent files. Checked by content |
| FR-03 | done | T12 passes. Rotation, variable frame rate, spaces, quotes and Unicode tested |
| FR-04 | not started |  |
| FR-05 | done | Order tested. Captions were tested on a local page, not a real video site |
| FR-06 | done | Tracks in another language, translated tracks and tracks where the spoken language is unknown are not used, and a note says so |
| FR-07 | partial | Language is chosen per window of up to 25 s, split at pauses, not per word. Real mixed speech not tested |
| FR-08 | partial | Never translated. Answer language comes in M5 |
| FR-09 | done | Silero voice detection first; without it, only total silence is recognised |
| FR-10 | partial | Confidence and flags stored. The rule that flagged text cannot support a claim alone comes in M5 |
| FR-11 | not started | Needs OCR words, so moved to M4 |
| FR-12 | not started |  |
| FR-13 | not started |  |
| FR-14 | not started |  |
| FR-15 | not started |  |
| FR-16 | not started |  |
| FR-17 | not started |  |
| FR-18 | not started |  |
| FR-19 | not started |  |
| FR-20 | not started |  |
| FR-21 | not started |  |
| FR-22 | not started |  |
| FR-23 | not started |  |
| FR-24 | not started |  |
| FR-25 | not started |  |
| FR-26 | not started |  |
| FR-27 | not started |  |
| FR-28 | not started |  |
| FR-29 | not started |  |
| FR-30 | done | Folder name is the first 16 characters of the SHA-256; the full hash, platform ID and title are in the manifest |
| FR-31 | done | Stage engine tested with fake stages; real stages arrive in M2 to M4 |
| FR-32 | not started |  |
| FR-33 | not started |  |
| FR-34 | done | `list`, `delete <id>`, `delete --all` |
| NFR-01 | not started |  |
| NFR-02 | partial | 0.37 (English) and 0.61 (Hindi) of the speech length on 2 cores; long videos not measured |
| NFR-03 | not started |  |
| NFR-04 | partial | Speech peaks at about 1 GB; viewing not built yet |
| NFR-05 | not started |  |
| SEC-01 | partial | Rule is in SKILL.md; T10 not run |
| SEC-02 | done | No shell use; a test scans every script |
| SEC-03 | done | Every yt-dlp connection goes through a local checking proxy, redirects included. Limit: behind another proxy that resolves names itself, only the name and literal addresses can be checked |
| SEC-04 | done | yt-dlp config files and browser cookies are off. A supplied cookie file is copied, never changed |
| SEC-05 | not started |  |
| SEC-06 | done | Packages pinned; models pinned by revision and SHA-256. Nothing is installed or downloaded without its own command. SKILL.md must tell Claude to ask first (M5) |
| PRV-01 | partial | Speech is processed locally; OCR and viewing not built yet |
| PRV-02 | not started |  |
| PRV-03 | not started |  |
| PRV-04 | done | Downloads are deleted when processing finishes, unless `--keep-video`. A user's file is never deleted |
| PRV-05 | partial | No telemetry. `doctor` sends an empty request to 3 hosts; `--offline` skips it |
| SK-01 | partial | SKILL.md is short; `references/` comes in M5 |
| SK-02 | partial | Temporary M0 description; the SRS text returns in M5 when it is true |
| SK-03 | not started |  |
| SK-04 | not started |  |
| SK-05 | not started |  |
| TST-01 | not started |  |
| TST-02 | done | Tests use generated clips and no network |
| TST-03 | partial | Claude Code cloud: scripts pass. All other apps: waiting for owner tests |
