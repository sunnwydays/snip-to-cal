# Watch for Done is parked

Sunny parked this on December 26, 2026. There was no recurring task worth building around, and missed or false alerts made it hard to trust. Codex and PowerShell were test cases. Leave general watching out of Summon until a specific need comes up.

## Recover the last working tree

The full prototype, including the final scrollbar fix, is in commit `ed430e1b783f2701a441af24c9ab7bdb0e8bcf7d` on the history of main. The local branch `parked/watch-for-done` points to it. The commit works even if that branch goes away.

From the repository root, inspect the old design or create a separate checkout for experiments.

```powershell
git show ed430e1:docs/waiting.md
git worktree add -b experiment/watch-for-done ../snip-to-cal-watch ed430e1
```

Use the original checkout's virtual environment for tests. The old checkout has the full version 1.3 Muse worker. Keep experiments in a test profile. Port only the pieces needed to the current branch. Restoring entire files could undo later printer, fix, router or browser changes.

## What was tried

- In the saved revision, `watch.py` selected a browser tab, download, terminal or screen region. `watch_window.py` captured windows and read text. `watch_signs.py` judged progress, prompts, errors and inactivity. `picker.py`, `downloads.py` and `scripts/muse-probe/watch.js` handled the other inputs.
- A completed Codex chat stayed waiting. A follow-up message containing “didn't work” then triggered a false failure. Recognizing a new “Worked for …” summary helped in synthetic tests, but a summary can be absent or scroll away.
- A VS Code PowerShell command finished without an alert. Windows read the hollow cursor as a short command. A scrollbar tick defeated the first fix. The last patch recognized the real final frame at nine box widths with a simulated preceding frame. A complete live rerun remained unverified.
- The existing tests passed 100 exact cases. Simulated OCR errors produced 50 misses in 1,200 cases. Rendered text passed 94/100 in dark Consolas and 96/100 in light Segoe UI. These are test cases, not estimates of everyday reliability.
- The active `watch.py` and `watch_cards.py` still support printer telemetry and isolated coding jobs. Keep their notifications, buttons and undo behavior intact. The printer has its own `watch_print` route. General page polling, screen selection, terminal and download watching are removed.

## If there is a reason to resume

Start with one real job and a completion event tied to that job. Test parallel jobs, cancellation, lost connections, input requests and background operation. Check for early, missed and duplicate notifications. Keep captured content local and out of logs. If reusing window capture, read the original responsiveness and empty-message safeguards first.

The local test folder is `Documents\code grind\_plans\snip-to-cal\waiting`. Its README covers Git Bash, hidden desktops and stand-ins. From that folder set `ROOT` to the recovered checkout and run the following against the prototype.

```bash
bash signs.sh "$ROOT"
bash real.sh "$ROOT" "consola.ttf 14 dark" "segoeui.ttf 15 light"
bash suites.sh "$ROOT" watch phrase window term dialog
"$PY" t_vscode.py "$ROOT"
```

The phrase suite predates the printer connector and expects “tell me when my print is done” to be unsupported. The local checklist `plans/try-watch-for-done.md` is ignored by Git. To reproduce the original checks, run a 20-second PowerShell count, include the cursor and scrollbar, and move focus away. In a separate test, watch a long Codex reply, leave a failure-like sentence in the draft and check that only the intended turn triggers an alert.
