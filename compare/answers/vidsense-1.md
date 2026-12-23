# Video 1: code.mp4 (coding tutorial)

**What the video is trying to say:** A small Python script lists products that are running low. It first fails because another process is writing to the database, and the author fixes it by letting the connection wait longer.

**1. Final version of `stock.py`**

Saved as `work/stock.py` (53 lines). Every line shown was read from the video and checked in the pictures [00:44-01:00].

**The file is not complete, so it will not run as it is.** The last line the video shows is line 53, `with connect() as conn:`. The lines under it are never visible. They must exist, because the program prints a result. I did not guess them. Python reports an IndentationError after line 53 until you add them.

**2. The error in the terminal**

`sqlite3.OperationalError: database is locked`

It appears at [00:30], after `$ python stock.py`, and is on screen for less than half a second. The speaker explains at [00:32]: "Another process was writing at the same time."

**3. What the author changed after the error**

The new code is on screen from [00:44], and the speaker names all three changes there:

- Line 7: `LOW_LIMIT = 15` became `LOW_LIMIT = 12`
- Line 23: `timeout=2.5` became `timeout=30`, in `conn = sqlite3.connect(path, timeout=30)`
- Line 25 is new: `conn.execute("PRAGMA foreign_keys=ON")`

I saw no other change in the visible lines. Nobody can tell whether the hidden lines after line 53 changed.

**4. What the program prints at the end**

`6 low items, value 1843.70` [00:58]

The speaker confirms it: "Now it runs, and we get six products."

**What I could not confirm:** The file says it is 72 seconds long, but I could not read a picture from the last few seconds (somewhere after [01:05]). The last picture I could read still shows the same output.

# Video 2: slides.mp4

**What the video is trying to say:** It is a silent set of five slides about running a service. Each slide is shown twice, and one line is different the second time.

**5. Every change**

- [00:09] Backup plan: "Keep copies for **30** days" became "Keep copies for **90** days"
- [00:27] Access rules: "Guests **can** read drafts" became "Guests **cannot** read drafts"
- [00:45] Server sizes: "Worker: **8** cores" became "Worker: **6** cores"
- [01:03] Release steps: "Release on **Thursday**" became "Release on **Wednesday**"
- [01:21] Limits: "Files up to **25** MB" became "Files up to **26** MB"

The times are when the changed slide appears.

**6. What the speaker says about backups**

Nothing: the video has no sound, so there is no speaker. Backups are only shown on the "Backup plan" slide [00:00-00:18]:

- Copy the database every 6 hours
- Keep copies for 30 days, changed to 90 days at [00:09]
- Test a restore each month

# Video 3: belt.mp4

**What the video shows:** Fruit and vegetables pass on a conveyor belt from right to left. There is no sound.

**7. The first nine items, in order**

1. Artichoke [00:05]
2. Red bell pepper [00:06]
3. Green apple [00:09]
4. Broccoli [00:10]
5. Cauliflower [00:12]
6. Grapefruit [00:14]
7. Lemon [00:17]
8. Pomegranate [00:18]
9. Pineapple [00:20]

Item 6 is a large, pinkish orange fruit. I take it for a grapefruit, but a large orange is possible.

**8. Total and pineapples**

**27 items pass, and 3 of them are pineapples** [00:20], [00:26], [00:57].

The other 18, after the first nine:

- 10 to 12: artichoke [00:24], pineapple [00:26], broccoli [00:28]
- 13 to 15: grapefruit [00:31], pomegranate [00:32], lemon [00:35]
- 16 to 18: red pepper [00:36], green apple [00:39], cauliflower [00:40]
- 19 to 21: red pepper and green apple, touching each other [00:45], lemon [00:48]
- 22 to 24: grapefruit [00:49], pomegranate [00:52], broccoli [00:52]
- 25 to 27: artichoke [00:55], pineapple [00:57], cauliflower [00:58]

I counted from one picture per second. Each item stays in view for about two seconds, so none should be missed. The marks on the belt jump at about [00:44], so the recording was probably cut there. The count is for what the video shows.
