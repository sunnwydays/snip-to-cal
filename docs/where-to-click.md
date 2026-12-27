# Where to click

Ask "where's the export button" and Summon circles it. [bar.md](bar.md#where-to-click) covers using it. This page explains how it works, what must keep working when you change it, and what was tested. Built December 26, 2026.

## Why a circle and not a click

The first idea was for Summon to do the clicking. Sunny chose the circle instead: it takes one look, works in any app, and needs almost none of the safety checks. In tests, a page with a fake notice got Haiku to click the wrong button 14 of 14 times. The clicking is planned and parked in `plans/12-get-me-there.md`.

## What happens

```text
Alt+Space ──► picture of the monitor, plus where the window in front is
you ask ────► a set phrase goes straight on; anything else, Haiku picks show_me
        ────► the picture is cut down to that window, without Summon's own cards
        ────► Sonnet answers: found or not, what to say, where it is and how big
        ────► the card goes in the corner, clear of the button, then the circle appears
```

| Part | Where |
| --- | --- |
| Set phrases that skip Haiku | `PHRASES` in `pointing.py` |
| When Haiku picks it | `show_me` in `TOOLS` and `SYSTEM`, in `router.py` |
| The window, the picture, the question to Sonnet and the drawing | `pointing.py` |
| Showing the circle and taking it away | `place_circle()`, `show_circle()` and `_watch_circle()` in `bar.py` |
| Keeping cards off it | `arrange()` and `_clear_of_circle()` in `bar.py` |

## Keep these true

- **Send the picture at full size, and ask for pixels.** If the API shrinks it, every point moves, so it is told to refuse instead. Above about 2560 x 1440, `_fitted()` shrinks it and scales the answer back.
- **Record the window when the picture is taken.** If it has moved by the time the answer comes, there is only the card.
- **Leave out our own cards.** You often ask again while the last card is up, and it could be covering the button.
- **Clicks always go through.** Fading a window out normally turns that off again at the end, so `LayeredWindow` has `click_through=True`.
- **Each circle watches only itself.** `_watch_circle()` stops if another has taken its place. Before that check, an old circle's timer removed the new one.
- **Allow for the bar handing focus back.** For a moment after the bar closes, it can still count as the window in front.
- **Keep what is on the screen out of the log.** The card quotes it, so the log gets `Result.logged`: "Circled it" or "Not in this window".
- **"What does this button do" is a question for `ask_screen`.** Haiku sent it to the circle until the tool's description and an example ruled that out.

## What was tested

| Test | Result |
| --- | --- |
| 18 questions on a made-up CAD window and website, three times | 18, 17 and 17 right, about 1.5 s each |
| 16 phrases through Haiku | All went to the right tool after the fix above |
| Saved corrections, replayed | None changed |
| The real bar on a hidden desktop | Clicks went through, focus never moved, and no card covered the circle in 14 places |

Both misses said to press Cancel on an open panel first. One question costs about 0.7 cents.

**Not tested:** real mouse clicks and Esc (simulated), and a real second monitor with different scaling (only the arithmetic was checked).

The scripts are in `C:\Users\iF3LL\Documents\code grind\_plans\snip-to-cal\on-screen-help\clicking\`: the ones starting with `app_`, described in part 10 of `results.txt`.

## Known limits

- **It can miss something you can see.** The first time it was used for real, it said the Codex panel wasn't visible when it was open in a screenshot taken later. On a made-up copy of that layout it found the icon 15 of 15 times, and removing Summon's cards didn't damage the picture. So it was probably a one-off by the model. The picture isn't kept, so there is no way to be sure. If it keeps happening, look for a fault in the app.
- **The circle doesn't follow scrolling.** It can point at the wrong spot until you click or 15 seconds pass.
- **It only sees the window in front,** so not the taskbar, or a menu that sticks out past the window.
- **What comes after the first click is a guess.**
