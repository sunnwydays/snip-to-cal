---
name: build-missing
description: Find what Summon couldn't do (from bar.jsonl), let Sunny pick, and build the picks with parallel subagents. Use for "/build-missing", "what's in the queue", or "add what you couldn't do".
---

# Build what was missing

## 1. Collect
Run `.venv\Scripts\python.exe .claude\skills\build-missing\misses.py [since]`.

Sort the lines into:
- **Unsupported**: no tool does it.
- **Broken**: a tool exists and failed. Reproduce it before believing a cause.
- **Already fixed**: check `TOOLS` and `_direct` in `router.py`, and `git log`, before listing anything.
- **Not a bug**: mishearings, greetings, something that wasn't installed or open.

## 2. Propose, then wait
List the unsupported and broken ones in a few lines each. Add close neighbours of each ask (asked "what's my volume" also suggests mics and switching devices), since these rarely reach the log. Say which are risky: anything that deletes or changes saved data. Don't build until Sunny picks, and leave out what Sunny rules out (deleting and moving calendar events was ruled out on 2026-12-24).

## 3. Build
- One subagent per independent area, with `isolation: "worktree"`, in the background. Do a small bug fix yourself and commit it first.
- Every brief says:
  - First run `git merge --ff-only main` (worktrees can start at `origin/main`, far behind).
  - Read `CLAUDE.md` and follow its Testing rules. Don't read the real log or saved files.
  - The exact phrases Sunny wants to say.
  - What else is being built at the same time; keep edits to shared files small.
  - `.venv` and `.env` are only in the main folder. Load the key with `load_dotenv(<main folder>\.env)`.
  - Never change real volume, devices or desktops, or take focus. Use stand-ins and list what needs a hand check.
  - Update `docs/bar.md`, commit on the worktree branch, report hashes, phrases, what was verified and what wasn't.

## 4. Merge and check
1. `git cherry-pick` each branch's commits onto `main`, one branch at a time. Expect conflicts in `router.py` (`phrase_call`) and `docs/bar.md`; usually both sides stay.
2. Add the new phrases to `BANK` in `phrases.py`.
3. Run every bank phrase through `router._direct`, with corrections, nicknames and shortcuts stubbed out. Send Haiku a few made-up phrases where two new tools could be confused.
4. Run `scripts\replay_corrections.py`.
5. Remove the worktrees and their branches.

## 5. Report
One list of what to check by hand, starting with Quit and restart. Add anything learned this run to Notes below.

## Notes from past runs

### 2026-12-24: audio, virtual desktops, help card, File Explorer
- Three agents took about 5 minutes side by side and needed no rework.
- Unsupported and broken looked alike in the log. "Couldn't move it" for File Explorer was really no window being found, which a minimized probe window showed.
- The log only has misses the app knew about. A wrong action that reports success shows up only if Sunny corrects it.
- The help card is a list in `phrases.py`, so it goes stale unless step 4.2 is done.

### Git overhead
- All three worktrees started at `origin/main`, 138 commits behind local `main`. Setting `"worktree": {"baseRef": "head"}` in `.claude/settings.json` should avoid it ([docs](https://code.claude.com/docs/en/worktrees)); not tried here.
- Five commits, two conflicts, both from two branches adding at the same spot. Small price for not having agents edit one tree at once.
- Worktrees live in `.claude/worktrees/`, which has to stay gitignored.
- Gitignored files aren't copied into a worktree, so scripts there can't find `.env` or `.venv`.
- Sunny's uncommitted edits in the main folder stay untouched by cherry-picks as long as no agent edits the same file.
- For one area, or two that share most of a file, skip worktrees and build in the main folder.
