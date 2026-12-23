"""python3 compare/score_code.py <final_stock.py> <file written by a tool>: how much of lines 1 to 53 is right, and what was made up."""
import sys
from difflib import SequenceMatcher
from pathlib import Path

SHOWN = 53      # the last two lines of the file are never on screen
want, got = (Path(p).read_text(encoding="utf-8").rstrip().split("\n") for p in sys.argv[1:3])
shown, hidden = want[:SHOWN], [x.strip() for x in want[SHOWN:]]
total = sum(len(x.rstrip()) for x in shown)
right = 0
for op, i1, i2, j1, j2 in SequenceMatcher(None, shown, got, autojunk=False).get_opcodes():
    if op == "equal":
        right += sum(len(x.rstrip()) for x in shown[i1:i2])
    else:       # line by line inside a block that differs
        for a, b in zip(shown[i1:i2], got[j1:j2]):
            right += sum(m.size for m in SequenceMatcher(None, a.rstrip(), b.rstrip(), autojunk=False).get_matching_blocks())
print(f"characters right in the lines shown: {100 * right / total:.1f}%")
print("lines right:", sum(a.rstrip() == b.rstrip() for a, b in zip(shown, got)), "of", SHOWN)
print("edits:", [e in "\n".join(got) for e in ("LOW_LIMIT = 12", "timeout=30)", "PRAGMA foreign_keys=ON")])
print("after the last line shown:", got[SHOWN:])
