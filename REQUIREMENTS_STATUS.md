# Requirements status

Updated after M1, 23 December 2026. **M0 is not finished**: the app tests in `docs/M0_TEST_GUIDE.md` are still to be run.

Run the tests with `python3 tests/run.py`. Download tests are skipped when yt-dlp is not installed.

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

## Requirements

| ID | Status | Notes |
|---|---|---|
| PR-01 | done | One folder, `skills/vidsense`; the ZIP is built from it |
| PR-02 | done | `build_zip.py` refuses other keys; tested |
| PR-03 | done | Tested from an unrelated folder with a space in its name |
| PR-04 | done | `doctor.py`. Tested on Linux only; macOS and Windows code is untested |
| PR-05 | partial | Budget and resume work for stages and downloads. Hashing a file is not interruptible |
| PR-06 | partial | Profile picked for 2 CPU / 4 GB; no heavy work to measure yet |
| PR-07 | done | One sentence, asks for the file, stops after 3 attempts without progress |
| PR-08 | not started |  |
| PR-09 | not started |  |
| PR-10 | partial | `doctor` names missing features; answers come in M5 |
| FR-01 | partial | Files and URLs work. `.vidsense.zip` import comes in M5. No download from a real video site has succeeded yet |
| FR-02 | done | T13 passes: corrupt, cut-off, audio-only and silent files. Checked by content |
| FR-03 | done | T12 passes. Rotation, variable frame rate, spaces, quotes and Unicode tested |
| FR-04 | not started |  |
| FR-05 | not started |  |
| FR-06 | not started |  |
| FR-07 | not started |  |
| FR-08 | not started |  |
| FR-09 | not started |  |
| FR-10 | not started |  |
| FR-11 | not started |  |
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
| NFR-02 | not started |  |
| NFR-03 | not started |  |
| NFR-04 | not started |  |
| NFR-05 | not started |  |
| SEC-01 | partial | Rule is in SKILL.md; T10 not run |
| SEC-02 | done | No shell use; a test scans every script |
| SEC-03 | done | Every yt-dlp connection goes through a local checking proxy, redirects included. Limit: behind another proxy that resolves names itself, only the name and literal addresses can be checked |
| SEC-04 | done | yt-dlp config files and browser cookies are off. A supplied cookie file is copied, never changed |
| SEC-05 | not started |  |
| SEC-06 | partial | yt-dlp pinned in `requirements.txt`; speech packages come in M2 |
| PRV-01 | not started |  |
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
