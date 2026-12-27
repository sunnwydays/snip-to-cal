"""Print the requests Summon couldn't do, failed at or was corrected on, oldest first, from bar.jsonl.

python .claude/skills/build-missing/misses.py [since, e.g. 20261224]
The output is private: show it in chat, never put it in a committed file.
"""
import json
import pathlib
import sys

since = sys.argv[1] if len(sys.argv) > 1 else ""
sys.stdout.reconfigure(encoding="utf-8")
log = pathlib.Path(__file__).resolve().parents[3] / "bar.jsonl"

for line in log.read_text(encoding="utf-8").splitlines():
    row = json.loads(line)
    if "text" not in row or row["ts"] < since:
        continue
    tools = [call[0] for call in row.get("calls") or []]
    if "cant_do" in tools:
        kind = "can't"
    elif "fix" in row:
        kind = "corrected"
    elif not row.get("ok", True):
        kind = "failed"
    else:
        continue
    print(f"{row['ts']}  {kind:9}  {row['text']!r}  {tools}  {row.get('title', '')}")
