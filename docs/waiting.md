# Tell me when it's done

Say "tell me when this is done" and Jarvis waits for it, then pops up. [bar.md](bar.md#waiting-for-something) covers using it. This page explains how it works, what must keep working when you change it, and what was tested. Built December 26, 2026.

## What happens

```text
"tell me when this is done"
  ├─ a chat or page that is busy ► the extension in Brave looks at its Stop button
  ├─ a browser is downloading ───► its unfinished file in the Downloads folder
  ├─ a terminal ─────────────────► the text in it, which Windows gives exactly
  ├─ a window as small as a dialog ► a picture of all of it
  └─ anything else ──────────────► you drag a box, on a page or in a window
every 2 seconds: look ► decide ► nothing yet, or a popup
```

| Part | Where |
| --- | --- |
| Which kind of watch a request starts, and the watches | `watch.py`. Each is a thread that only sets plain values |
| Whether it's over, from what it says and shows | `Judge` in `watch_signs.py`. It gets text and pictures, so you can try it on made-up ones |
| Pictures of a window, reading them, and a terminal's text | `watch_window.py` |
| Files being downloaded | `downloads.py` |
| Dimming the screen to drag a box | `picker.py` |
| The card, the pill and the popup | `watch_cards.py`. `bar.py` calls its `tick()` |
| The page's side | `scripts/muse-probe/watch.js` |
| Set phrases that skip Haiku | The end of `watch.py` |

## How it decides

| Sign | What it tells you |
| --- | --- |
| A new line says it failed, or that it's done | "may have failed" or "is done", with the line |
| A moving percentage reaches 100 | "is done" |
| A terminal is back at its prompt | "is done" |
| "Loading" or a number was there, moved, and is gone | "is done" |
| A terminal asks "continue? [y/n]" or for a password | "needs an answer" |
| It moved, then stood still for 20 seconds to 3 minutes, depending on its longest pause so far | "stopped changing", with a picture |
| "45%" hasn't moved for 15 minutes | "may be stuck" |

Most of the code is about not being fooled:

- **Words** count in short lines that weren't there when you asked. In a paragraph or a chat reply they mean nothing, as "it failed right after the upload" can be about anything.
- **Numbers** count once they move. In a list, every file has to get there, also the ones still at 0%. One that had stopped at 12% before you asked doesn't hold it up.
- **In a log** only the end counts, plus lines that change in place. "[888/900] Building" that has moved up is history.
- **"Printing" in a menu** was there all along, so it only delays the news until nothing has moved for 20 seconds.
- **If nothing is going on when you ask,** it waits for the first change, and the card says so. After that change it waits 4 more seconds. If a number starts to move or a reply starts to grow, you asked too early, and it waits for the end after all. A terminal at its prompt waits for your next command.

## Keep these true

- **Nothing it sees leaves the PC.** Haiku only gets your words, and only if no set phrase matches. The log says "Watching a Box", never what is in it.
- **Post an empty message after each picture of a window.** Asking a program to draw itself can use up a message it was about to fetch. Some, such as Tk ones, then stand still until the next one. On a hidden desktop this froze a test window about once in 9 looks, and never in over 1,300 with the empty message.
- **Check that a window answers before asking for its picture.** Asking a frozen one would hang the thread.
- **Browsers don't draw while covered.** Their picture is then an old one, so web pages go through the extension. Other apps built on a browser wait until you can see them, unless they turn that off, as VS Code does.
- **Time it couldn't see doesn't count.** `Watch.clock` stops while a window is minimized, the PC is locked or asleep, or Brave doesn't answer. Otherwise waking up would look like the end.
- **Text read off a picture differs a little each time,** so its lines are compared loosely. A line that says "failed" or "done" is still never the same as one that doesn't, or "saving" and "save failed" would be one line. Text from a page or terminal is exact, and so is the comparison.
- **Keep to the same tab of a terminal.** The reader stays with the tab it found first. Finding it again would give whichever tab is open.
- **A download is known by its file number,** which stays the same when it gets its real name. Its size says little, as a browser can write several parts at once.
- **Restack the corner** after a card opens, changes or closes, or cards overlap.
- **The picker never takes focus and never leaves the screen covered,** whatever goes wrong. Opening the bar takes it down first, so it isn't in the bar's picture of the screen.

## What was tested

All with made-up pages, windows and files. Windows were on a hidden desktop, and the browser was a throwaway Chromium with the real extension. The scripts are outside the repo, in `Documents\code grind\_plans\snip-to-cal\waiting\`, with a README.

| Test | Result |
| --- | --- |
| 100 made-up screens, played second by second | All told the right thing at the right time |
| The 59 of them that show an app, drawn in Windows' own font at three sizes and read off the picture | All right |
| The 41 that show a terminal, drawn in terminal fonts and read off the picture | 37 to 39 right. The rest are told later, as "stopped changing" |
| PowerShell prompts and commands read off a picture: 8 folders, 13 sizes, 2 fonts | 413 of 416 recognized |
| A chat in a hidden tab, and one that can't draw while hidden | Told 5 to 8 seconds after the reply ended |
| A real download, cancelled ones, two at once | Right |
| Classic consoles, PowerShell and Windows Terminal, minimized or with another tab open | Right |
| The real bar, from typing the request to the popup | Told about 8 seconds after it finished |
| Chats, a page and windows while every CPU core is busy, as in a render | Right, up to 6 seconds later |
| About 120 phrasings without Haiku, and 14 with | All went where they should |
| Saved corrections, replayed | None changed |

**Not tested:** the real claude.ai and other chat sites, real mouse drags, a real second monitor, and real renders or uploads.

If you change how text is read or judged, draw the text in the font it will have and read that with `watch_window.read()`. Made-up misreadings missed the ones that matter: Windows reads `PS C:\code grind\app>` as `PS C: grind\app>`, and leaves out a `$` that stands alone. And keep test windows on the screen, behind others: one parked off the screen can show its previous picture once more.

## Known limits

- **It forgets when Jarvis quits or restarts.**
- **Minimized windows can't be seen,** except terminals. The pill turns amber until you bring it back.
- **Chats in desktop apps** need a box. For a Codex pane, Jarvis looks for a new “Worked for 1m 2s” line instead of treating chat text as job status. Include the footer so it can recognize the pane while the reply is still running. A short reply without that line or a line that scrolls away can leave only the “stopped changing” fallback.
- **A chat site can rename its Stop button.** `watch.js` knows "Stop", "Interrupt" and "Cancel ..."; otherwise it goes by whether the text still grows.
- **Terminals inside other apps,** such as VS Code's, are read off a picture. PowerShell and Git Bash prompts are recognized. A bare `$` or `cmd`'s prompt often isn't, so it says "stopped changing" one to three minutes later, or 15 after a command that printed nothing.
- **A lone number is sometimes missed** in a picture. Include the words around it in the box.
