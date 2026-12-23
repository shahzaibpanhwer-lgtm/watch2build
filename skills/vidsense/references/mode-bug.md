# Bug recordings

Give, after the main message:

1. **Expected result**: what should have happened. If nobody says it, write "not stated".
2. **What happened instead**, with the time.
3. **Steps to reproduce**: every click, input and page before the fault, numbered, with times.
4. **Exact error text**, copied from the picture. Include codes, file names and line numbers.
5. **Moment of failure**: the first time that something is wrong, which is often before the error message.
6. **The fix**, if one is shown: what was changed, and whether the video shows it working afterwards. A terminal can still show an old message.
7. **Where to look**: your view, marked as such. In a code session you may search the project for the error text, file names and labels.

How to find it:

- Errors can be on screen for less than a second. Look at frames with `shown only briefly`, `error on screen` or `text changed` in `look`.
- `VS search <id> "error"`, and also `failed`, `exception`, `cannot`, `undefined`, 404 or 500.
- Zoom in around the failure with `--window 5`, and compare the picture before with the one after.
- Note what can be seen of the environment: address, browser, version, account type, clock. Leave out private data.
- Another error that nobody mentions is worth reporting too, separately.
- Passwords or keys on screen: tell the user when they are visible and to cut that part before they share the recording. Look at the pictures for the whole stretch, not only the first moment.
- If the cause is not visible, say so. A guess is a guess.
