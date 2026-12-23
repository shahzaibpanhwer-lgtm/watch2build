# Requirements status

Updated after M0 build, 23 December 2026. **M0 is not finished**: the app tests in `docs/M0_TEST_GUIDE.md` are still to be run.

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
| PR-05 | not started |  |
| PR-06 | partial | Profile picked for 2 CPU / 4 GB; no heavy work to measure yet |
| PR-07 | not started |  |
| PR-08 | not started |  |
| PR-09 | not started |  |
| PR-10 | partial | `doctor` names missing features; answers come in M5 |
| FR-01 | not started |  |
| FR-02 | partial | Content check and clear errors; missing-audio handling comes with M2 |
| FR-03 | partial | Spaces, quotes, Unicode and leading dashes tested; rotation and variable frame rate not tested |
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
| FR-30 | not started |  |
| FR-31 | not started |  |
| FR-32 | not started |  |
| FR-33 | not started |  |
| FR-34 | not started |  |
| NFR-01 | not started |  |
| NFR-02 | not started |  |
| NFR-03 | not started |  |
| NFR-04 | not started |  |
| NFR-05 | not started |  |
| SEC-01 | partial | Rule is in SKILL.md; T10 not run |
| SEC-02 | partial | No shell use in current scripts; the test scans every script |
| SEC-03 | not started |  |
| SEC-04 | not started |  |
| SEC-05 | not started |  |
| SEC-06 | not started |  |
| PRV-01 | not started |  |
| PRV-02 | not started |  |
| PRV-03 | not started |  |
| PRV-04 | not started |  |
| PRV-05 | partial | No telemetry. `doctor` sends an empty request to 3 hosts; `--offline` skips it |
| SK-01 | partial | SKILL.md is short; `references/` comes in M5 |
| SK-02 | partial | Temporary M0 description; the SRS text returns in M5 when it is true |
| SK-03 | not started |  |
| SK-04 | not started |  |
| SK-05 | not started |  |
| TST-01 | not started |  |
| TST-02 | done | Tests use generated clips and no network |
| TST-03 | partial | Claude Code cloud: scripts pass. All other apps: waiting for owner tests |
