# Small fixes is removed

Sunny removed this on December 29, 2026. It worked, but it was hardly used (5 hand-offs against 27 "ask Claude" requests), it was about 1,700 lines, and a slightly unusual "ask" could turn into a fix. "In Vibe 3D ask Claude hello" started a background agent. "Ask Claude in summon to ..." covers the same need with one more Enter.

## What it did

"Fix the typo in README in summon", "make it so that ... in <project>" or the `fx` shortcut ran a coding CLI (Claude, Codex or Antigravity) in the background, in a separate copy of the project. If the words pointed at the screen, you circled what you meant first. A popup then said what changed in one line and offered **Commit & push**, **Commit**, **Keep** and **Discard**, with the diff a click away. "Show my fixes" listed the ones not dealt with yet.

## Get the code back

The last version is commit `c105d33` on the history of main.

```powershell
git show c105d33:docs/bar.md            # how it behaved: "Small fixes"
git show c105d33:fixes.py
git worktree add ../summon-fixes c105d33   # a full copy
```

Run the copy with this checkout's `.venv`. It needs its own `.env`.

`git log --grep="Remove small fixes"` finds the commit that took it out. Its diff is the list of everything to wire up again. Reverting it works while the files around it haven't changed much; after that, restore `fixes.py` and `pen.py` whole and copy the rest by hand:

| File | What was there |
| --- | --- |
| `fixes.py` | Everything about a fix: phrases, choosing the CLI, worktrees, the prompt, commit, push, undo |
| `pen.py` | Circling on a still of the screen, and the pictures the agent gets |
| `router.py` | Tools `hand_off_fix` and `list_fixes` with their examples, `fixes.phrase` in `_direct`, `opens_pen` |
| `bar.py` | `draw_on`, no loading card while you draw, and `shot.info["ours"]`, the monitor's rectangle |
| `watch.py`, `watch_cards.py` | A popup's own buttons, "•••", a clickable size line, and a card while a push runs |
| `glass.py`, `actions.py` | The blue `Main` button, `DOTS`, clickable labels, `Link`, `Result.more` and `Result.intro` |
| `shortcuts.py`, `suggest.py` | The `fx` shortcut |
| `connectors.py`, `corrections.py`, `phrases.py`, `tray.py` | On/off, replayable inputs, examples, and stopping agents on Quit |

Also take out the `code` answer of `cant_do` in `router.py`, which now sends these requests to "Ask Claude".

## Worth keeping if it comes back

- **Separate copy:** `git worktree add --detach` under `%LOCALAPPDATA%\Summon\Fixes`. The real project isn't touched until you click.
- **Taking a fix over:** `git add -A` and `git diff --binary <base>` in the copy, then `git apply --check` before `git apply` in the project. A conflict changes nothing.
- **Committing only the fix:** `git commit --only -- <files>`, so other edits, staged or not, stay out. If you have edits in the same file, it only offers Keep.
- **Pushing:** the button says how many other commits would go too, and asks again if there are more by then. Never force.
- **Agents never commit or push.** The prompt says so, and only a click does it.
- **The reply is the commit message:** first line an imperative subject under 60 characters, then 1-2 sentences, then an optional "Unsure: ..." line, which the popup shows.
- **Pictures** stay outside the copy, or they end up in the fix, and are deleted when the agent is done.
- **Full model names.** An older CLI takes "sonnet" and "opus" to mean older models.

Sunny's choices: circle by default when the words point at the screen, no back-and-forth about the drawing, Sonnet at medium effort unless Opus is named, and few buttons with Commit & push first.

## What went wrong

- **It competed with "ask Claude".** Both name an agent and a project, and Haiku picked by meaning. The phrase rules grew to about 180 lines to tell a code change from moving a window, a git command or a Dash note.
- **It wasn't clear an agent had started.** After the mistaken hand-off, Sunny couldn't tell what had happened. The card said "Waiting for Claude on vibe_3d", like the one for a print.

## If you want something similar

Start smaller. Let "fix ..." fill in the Claude box with the project picked and the screenshot attached, using `ask_agent`. If circling is what's missed, `pen.py` works without the rest. For background work, use one unmistakable phrase such as "hand off ..." and don't let Haiku choose it.

The tests are in `Documents\code grind\_plans\snip-to-cal\fixes`: `test_fixes.py` (throwaway repos, no API), `t_pen.py`, `render_cards.py`, and `live.py`, which runs a real agent. They need the old code.
