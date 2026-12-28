# The media card

Controls whatever is playing on the PC, such as a video in Brave or a song in Spotify, without leaving the window you're in.

![The media card: title, timeline, play button, skips and speed](media.png)

Open it with the **Media** button in the bar, or say "what's playing". If several things are open, it takes the one that is playing.

## On the card

| Do this | To |
| --- | --- |
| Click the title | Go to the window and tab it plays in, even on another desktop |
| Click the timeline | Jump there. Pointing at it shows the time you'd land on |
| Scroll anywhere on the card | Skip 5 seconds a notch: down is forward, up is back |
| **5**, **10**, **30** | Skip that many seconds. Forward is the top row, and the same skip back is right below it |
| **−** and **+** | Change the speed by 0.25, from 0.25× to 3× |
| **0.5×** to **2×** | Set that speed |
| Curved arrow | Take back the last press. It appears after the first one |

The card opens pinned in the bottom-right corner, so it stays while you watch. Asking again uses the same card. When there is nothing left to control, such as after you close the tab, it unpins itself and closes 10 seconds later. If something plays before then, in any app, the card switches to it and pins itself again. Something paused keeps its card. Unpin it yourself and it closes after 3 seconds.

A dimmed button is something the app doesn't allow right now, like skipping in a live stream. If a press fails, the line under the title says why for 4 seconds.

## By voice

These go in the bar and don't need Haiku. Looser wording works too, but takes a second or two longer.

| Say | Does |
| --- | --- |
| "pause", "next", "previous" | Presses the media key |
| "pause my YouTube Music", "pause the video", "resume my music", "pause the lofi one" | Plays or pauses just that one, even with something else playing. The last kind, by a word in the title, goes through Haiku |
| "go back 30 seconds", "skip ahead 2 minutes", "go to 5:30" | Moves in it |
| "1.5x speed", "video normal speed", "double speed" | Sets the speed. The words can be in any order |
| "faster", "slow down" | Changes the speed by 0.25 |
| "go to the video", "switch to my music" | Goes to its window |
| "undo" | Takes back the last of these, except going to the window |

The card itself doesn't listen, unlike other cards. The microphone hears the video too, so someone in it saying "okay" would close the card.

## What works where

| | Video in Brave | Other browsers | Apps like Spotify |
| --- | --- | --- | --- |
| Play, pause, next, previous | Yes | Yes | Yes |
| Timeline and skips | If the site allows it | If the site allows it | If the app allows it |
| Go to its window | Yes, and its tab | Yes, and its tab | Yes |
| Speed | Yes | No | No |

Only Brave has been tried for real. The rest should work the same way, since Windows handles it.

## How it works

Three separate parts of the PC do the work:

1. **Windows' media controls** do the playing, pausing and skipping. Apps and browsers tell Windows what they're playing so that media keys work, and [media.py](../media.py) uses the same connection. It gives the title, position and length, and what the app allows.
2. **Windows' accessibility system** finds the tab. It is what screen readers use, and it lists the name of every browser tab. [tabs.py](../tabs.py) finds the one with the same title and selects it. That can take a second when the tab is behind others.
3. **The Summon extension in Brave** sets the speed, because Brave doesn't let Windows do it. It finds the page with that title and changes the speed of the video itself, as speed controller extensions do. See [Video speed](muse.md#video-speed).

The extension also plays or pauses **one tab out of several**. Brave gives Windows a single control for all its tabs, so Windows can't tell YouTube Music from a YouTube video. The extension can, by the tab's address or title. If two tabs fit, it pauses the one that is playing, and the one you looked at last if both are. "Resume" goes back to the one it paused. Without the extension, naming a site controls whatever Brave played last.

### Keeping up with the app

- **A press shows at once.** The card changes before the app has answered, so four quick clicks on +10 feel like four clicks.
- **Then it checks.** It asks Windows once a second what is playing, and corrects itself if you paused or changed video in the app. It waits 0.7 seconds after a press first, since apps take a moment to report a change and the old answer would make the button flicker back.
- **The time runs by itself.** Apps only report their position now and then, so the card counts on from the last report, at the current speed.
- **Scrolling is sent as one skip.** The time moves with every notch, but the app is told once, 0.15 seconds after you stop.

### Why nothing moves

The card has one width and, for each app, one height. Titles are cut to fit, and buttons dim instead of disappearing, so a second click always lands on the same button.

## Limits

- The tab and the video are found by title. With two tabs of the same name, it can go to the wrong one.
- Some sites force their own speed. The card says so.
- The speed can't change while Muse is answering a question, because both use the extension.
- In a private window the speed stays dimmed unless the extension is allowed there.

## Where to change things

| What | Where |
| --- | --- |
| What each button does, and the speed limits (`SPEEDS`) | `Player` and `control_media` in [actions.py](../actions.py) |
| The phrases | `media_phrase` and `_speed_in` in [actions.py](../actions.py) |
| Playing or pausing one tab | `_play_pause_tab` in [actions.py](../actions.py), and `playPause` in [worker.js](../scripts/muse-probe/worker.js). Reload the extension after a change |
| The layout | `_draw_media` in [glass.py](../glass.py) |
| Seconds per scroll notch | `SCROLL_S` in [glass.py](../glass.py) |
| How long it stays once nothing is left to control, how long after a press, and how often it checks | `PLAYER_GONE_S`, `PLAYER_PRESS_S` and `PLAYER_EVERY_MS` in [bar.py](../bar.py) |
| Finding the video and setting its speed | `mediaSpeed` and `speed` in [worker.js](../scripts/muse-probe/worker.js). Reload the extension after a change |
