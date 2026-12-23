# Tutorial videos

Give, after the key points:

1. **Before you start**: tools, accounts and versions that the video names. Do not add your own unless marked "My view".
2. **Steps** in order, each with a time.
3. **Commands**, exactly as typed on screen. Check each one in a picture.
4. **Files**: the final code, by file name.
5. **Mistakes shown**: errors in the video, their cause and the fix.
6. Version numbers that were shown. If none were shown, say so.

## Giving code from the video

1. `VS code <id>` lists the files, their versions and the lines that were never visible.
2. `VS code <id> --file server.js` cuts out the pictures needed for the latest version. For an older one add `--version 1`.
3. **Open every picture in `crops`.** Write what you see, line by line, to a text file. Keep blank lines, indentation and symbols. `write` shows which lines to give and where a gap must stay as `# [not visible in video]`.
   - Never fill a gap, also when you are sure what belongs there.
   - Write `[hidden secret]` in place of a password or key.
   - Copy mistakes in the code too. You may point them out separately as your view.
4. `VS save-code <id> --file server.js --from <your text file>` compares your text with what was read from the video.
   - `"saved": false` means that some lines differ (the exit code is 0). Open the pictures in `crops` and read those lines again, character by character. Many differences are mistakes of the script, but some are yours, for example a missing `;` or `l` for `1`. Confirm a line only if you looked at it again.
   - Then run it again with `--confirm 4,17` for lines you now see clearly, and `--unsure 9` for lines you still cannot read. Those make the label `partial`.
5. Give the user the saved file and its label. `--to <folder of the user>` puts a copy where they can find it. **Say every sentence in `tell_the_user`**, also when the label is `verified`.

| Label | Tell the user |
|---|---|
| `verified` | Every line shown was read from the video and checked |
| `unchecked` | Nobody has looked at it yet. Do steps 2 to 4 first |
| `partial` | Some lines are missing or unclear, or the file goes on after the last line shown. Name them |
| `unreadable` | Too unclear to use |

- `lines` are the numbers in the finished file. `numbers_on_screen` is there when the picture shows other numbers, because lines were added above later.
- The pictures of the `code` command can be the same as frames you already opened. Do not open them twice.
- **What changed between versions:** `VS code <id> --file server.js --compare 1 3`. Check the changes in the `crops`. `not_shown_before` and `not_shown_after` are lines that one version never showed, so nobody can say whether they changed. You do not need to save both versions for that.
- Code that you complete or improve yourself is separate from the video's code, and marked as yours.
- `VS save-code` checks the syntax only. Nothing is run. Never write that the code works.
