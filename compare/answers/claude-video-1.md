**Video 1: code.mp4**

1. I saved the final version as `work/stock.py`. **The last three lines of code are my guess.** The video never scrolls past line 53 (`with connect() as conn:`), so the body of that block is never on screen. Lines 1–53 are copied from the video. After them I added code that prints a line in the same format as the video, and marked it with a comment. Replace it if you have the original.

2. The error is `sqlite3.OperationalError: database is locked`. It appears at 0:30 and is on screen for only about half a second.

3. The author made three changes, visible from 0:44:
   - Line 7: `LOW_LIMIT = 15` became `LOW_LIMIT = 12`.
   - Line 23: `timeout=2.5` became `timeout=30`, so the program waits longer for a busy database.
   - Line 25 is new: `conn.execute("PRAGMA foreign_keys=ON")`.

   The longer timeout is the one that deals with the error. The author says another process was writing at the same time.

4. It prints `6 low items, value 1843.70` (from 0:58).

**Video 2: slides.mp4**

5. All five slides are shown twice, with one change each:

   | Time of change | Slide | Before | After |
   |---|---|---|---|
   | 0:09 | Backup plan | Keep copies for **30** days | Keep copies for **90** days |
   | 0:27 | Access rules | Guests **can** read drafts | Guests **cannot** read drafts |
   | 0:45 | Server sizes | Worker: **8** cores | Worker: **6** cores |
   | 1:03 | Release steps | Release on **Thursday** | Release on **Wednesday** |
   | 1:21 | Limits | Files up to **25** MB | Files up to **26** MB |

6. Nothing: the video has no sound track, so there is no speaker to hear. The "Backup plan" slide (0:00–0:18) says: copy the database every 6 hours, keep copies for 30 days (changed to 90 days at 0:09), and test a restore each month.

**Video 3: belt.mp4**

7. The first nine items are:
   1. Artichoke
   2. Red bell pepper
   3. Green apple
   4. Broccoli
   5. Cauliflower
   6. Grapefruit (it has a pink blush, but it could be taken for an orange)
   7. Lemon
   8. Pomegranate
   9. Pineapple

8. **27 items** pass in total, and **3 of them are pineapples** (at about 0:20, 0:25 and 0:57). Each of the nine kinds passes three times.
