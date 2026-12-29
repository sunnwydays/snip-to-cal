# The bar

Press **Alt+Space** (or F15, or the forward mouse button) in any window and say what you want, or type it and press Enter. For a visual tour, open [demo.html](demo.html). For how it works inside, open [architecture.html](architecture.html).

Written December 22, 2026. The reasons behind the design are in [ARCHITECTURE.md](../ARCHITECTURE.md).

## What it can do

| Say or type | What happens | Uses Haiku? |
| --- | --- | --- |
| "what can you do?", "help" | Shows [examples to click](#what-can-you-do) | No for these forms |
| "Ask Muse when the next GO train leaves for Union" | Sends the question to [Muse](#asking-muse) and shows the reply with Copy and a button that opens Muse | No |
| "open Muse", "open in Muse" | Brings the Muse chat to the front | No |
| "tell Alex I'm running late", "message Lab Group: I'm outside" | Shows who it's going to, waits 5 seconds for Cancel, then [sends it on Discord](#discord) | No for these forms |
| "any new Discord messages?", "did Alex message me?", "what did Alex say?" | Shows [new Discord messages](#discord) without marking them as read | No for these forms |
| "notepad" | Switches to Notepad if it's open, otherwise opens it | No |
| "open notepad in a new window" | Opens another window | Yes |
| "close notepad" | Closes the Notepad window you used last. Notepad may ask to save | Yes |
| "close all my notepad windows" | Closes every Notepad window | Yes |
| "close this window" | Closes the window you were in when you opened the bar | No |
| "put this on the left" (or right, top, bottom), "put this on my left monitor", "minimize this", "maximize" | Moves that window | No |
| "put paper on my left and VS Code on my right", "minimize Discord" | Moves [windows you name](#windows) | Yes |
| "what VS Code windows do I have open" | A card with a button per window, which switches to it | Yes |
| "move VS Code recipes to my second virtual desktop", "move this to the next desktop" | Sends the window to that [virtual desktop](#virtual-desktops) | Yes, but not for "this" |
| "bring Spotify here" | Brings a window over from another desktop | No for an app's name |
| "switch to desktop 2", "next desktop", "previous desktop" | Switches [virtual desktops](#virtual-desktops) | No for these forms |
| "what's on my other desktop?", "what's on desktop 2" | Lists those windows, each a button that goes to it | No for these forms |
| "keep this window on top", "put this on top", "pin this", "unpin" | Keeps a window above the others, or lets it go. "on the top" or "top half" moves it there instead. "unpin" from another window unpins what you pinned | No for these forms |
| "go back" | Switches to the window you used before this one | No |
| "open the summon project", "summon, VS Code", "vscode summon" | Opens that folder in VS Code, or switches to its window. A folder VS Code hasn't had open is looked for on the PC, and git repos win over other folders of the same name. A full path opens exactly that folder, and if VS Code has had two folders with the same name open, it asks which | No, unless the name is new or misheard |
| "git pull", "push summon", "git status in summon", "git log", "git fetch" | Runs [git](#git-and-terminal) in that project, or in the VS Code window you were in | No, unless the name is far off |
| "open a terminal in summon and type npm install", "commit summon with message fix the timer" | Opens a [terminal](#git-and-terminal) there with the command typed. You press Enter | Yes |
| "close this tab", "close all tabs" | Closes [tabs](#tabs) in the window you were in | No |
| "close all my YouTube tabs" | Closes every browser tab with YouTube in its title | No |
| "close the YouTube tab" | Closes it, asking which if there are several | Yes |
| "vscode" | Haiku works out you mean Visual Studio Code, opens it and remembers | First time only |
| "Settings, Notepad and Gmail" | Opens or switches to each app or [bookmark](#bookmarks) | No for exact names |
| "find my ECE345 midterm" | Lists up to 5 files; arrows and Enter open one. Spaces, dashes, underscores and dots in names count as the same. Needs Everything running, and says so if it isn't | Yes |
| "open my recipes folder", "open my resume" | Opens it if exactly one file or folder has that name; a git repo wins over other folders. Any file search that finds only one thing opens it too. Otherwise, and for programs and scripts, lists them | Yes |
| "google best ramen" or "search for ramen" | Opens a browser search | No |
| "search YouTube for ramen", "YouTube, ramen", "YouTube video about ramen" | Searches YouTube for your exact words. Works for any site in your [shortcuts](#shortcuts) | No |
| "is it going to snow tomorrow" | Haiku opens a browser search for your words | Yes |
| "open github.com" | Opens the website | No |
| "Google Drive", "open YouTube", "localhost" | Opens that [bookmark](#bookmarks) in your default browser, even if an app has the same name | No |
| "new Google Doc", "create a Google Sheet", "new slides" | Opens a blank one | No |
| "3D designs/vibe", "open documents/recipes", "designs/vibe in VS Code" | A slash means a path: opens the last folder, inside the ones before it. They needn't be right next to each other. "find" lists it instead, and it asks if several fit | No, if there is such a folder |
| "directions to Union Station by transit", "how long does it take to get to Kitchener?", "maps ramen near campus", "ramen Google Maps" | Opens [Google Maps](#google-maps) there | No for these forms |
| "how do I get to the ROM?" | The same. Haiku first checks that it is a place | First time only |
| "bookmark this as circuits notes" | Saves the link you copied as a [bookmark](#bookmarks) | No for these forms |
| "open Reddit" | A site with no bookmark: opens the installed app if there is one, otherwise the website | First time only |
| "volume up", "mute", "pause", "next", "previous" | Sends the media key | No for built-in phrases |
| "lock", "sleep", "hibernate" | Locks, sleeps or hibernates the PC | No for exact phrases |
| "volume 25", "set the volume to 30" | Sets that level | No for these forms |
| "what's my output device", "what mics do I have", "check my mic volume", "am I muted?" | Shows the [audio device](#audio-devices), its volume or the connected ones | No for these forms |
| "volume mixer", "what's making noise" | Lists [each app's volume](#app-volumes); click one to mute it | No for these forms |
| "mute Discord", "Brave volume 30", "turn Spotify down" | Changes [that app only](#app-volumes) | No for an app's name |
| "brightness 40", "dim my left monitor", "what's my brightness" | Sets or shows [screen brightness](#brightness) | No for these forms |
| "what's playing", "go back 30 seconds", "go to 5:30", "pause Spotify", "pause my YouTube Music" | Shows and controls [what's playing](#what-is-playing) | No for these forms |
| "1.5x speed", "speed 2", "normal speed", "double speed", "faster", "slow down" | Sets the [speed](#what-is-playing) of what plays in the browser. The words can be in any order. "Faster" and "slower" go by 0.25 | No for these forms |
| "go to the video", "switch to the music", "show me the video" | Goes to the window or tab that is playing | No for these forms |
| "PC stats", "what's using my RAM", "CPU usage", "GPU usage", "what are my PC specs", "how much battery do I have", "how much storage is left" | Shows [how the PC is doing](#pc-stats) | No for these forms |
| "AI usage" or just "usage", "what's my Claude usage?", "how much Antigravity do I have left?", "Codex quota" | Shows concentric 7d (outer) and 5h (inner) usage rings with weekly pacing ticks for Claude, Codex and Antigravity, instant from cache with silent background refresh and a header Refresh icon. Each one says what time it resets; point at the times to see how long is left instead. Claude's numbers come from Anthropic using Claude Code's login (read only); if that fails they are estimated from local logs and marked "est.". Codex's come from its own CLI, or its last session log if that fails. A tool that isn't installed is left out (asking for it by name says so), and one with no known usage shows "—" with "Sign in", "Not used yet" or "Unavailable" | No for these forms |
| "what's on my clipboard", "what did I copy before this" | Lists the [last things you copied](#clipboard-history); click one to copy it again | No for these forms |
| "use my headphones", "switch mic to the webcam" | Switches the [output or mic](#audio-devices) | No for these forms, if a connected device fits |
| "mute my mic", "unmute my mic", "mic volume 70" | Mutes the mic or sets its level | No for these forms |
| "night light on", "turn off night light", "toggle night light", "night light 40%" | Turns Windows Night light on or off, flips it, or sets its strength (which turns it on, with a short blink if it was already on) | No for these forms |
| "what's 320 x 3", "18% of 64", "5 miles in km" | [Works it out](#answers) on a card, with Copy | No |
| "capital of Australia" | [Answers on a card](#answers), with Copy and Search | Yes |
| "set a 10 minute timer" | A [countdown](#timers-and-reminders) in the corner, then a popup | No for this form |
| "what are you waiting for?", "stop watching" | Shows or stops active print notifications and small fixes | No |
| "how's my print", "printer status", "is my print done" | Shows live [3D printer status](#3d-printer) (only when paired/enabled) | No for these forms |
| "tell me when my print is done", "watch my print" | Watches the active 3D print and pops up when it finishes, pauses or fails | No for these forms |
| "hand off a fix in <project>: <task>", "have Opus fix ...", "have Codex fix ..." | Hands a small fix to a coding CLI in an isolated worktree copy, [to commit and push with a click](#small-fixes) | No for these forms |
| "change ... in <project>", "change <project> so ...", "make it so that ... in <project>", "in <project>, make ..." | Also a small fix, since you named the project. Its window, branch and opening it still work as before | No for these forms |
| "make it so that ...", "change this", "fix this" | A small fix if that is what you mean, in the project of the VS Code window in front, or it asks which | Yes |
| "fix this in <project>, the button overlaps" | [Circle what you mean](#small-fixes) on the screen, and a coding CLI fixes it | No for this form |
| "show my fixes", "pending fixes" | Shows running and finished small fixes waiting for review | No |
| "undo", "again" | [Takes back or repeats the last request](#undo-and-again) | No |
| "google this", "open this link" | Searches for, or opens, what you copied | No |
| "add this to Buy" | Adds what you copied to Dash | Yes, without seeing what you copied |
| "dentist Tuesday at 3" | Adds it to Google Calendar, with Undo and Open | Yes |
| "add this to my calendar" (or "just the midterm") | Reads the events on screen and adds them | Yes, with the screenshot |
| "save the ECE345 midterm" (no day said) | Finds that event on screen and adds it | Yes, with the screenshot |
| "save this as study group, remind me 2 hours before" | Your words win, and the screen fills in the rest | Yes, with the screenshot |
| "add what I copied to my calendar" | Reads the events in the copied text and adds them | Yes, with the text |
| "remind me in 20 minutes to stretch" | A popup later today | Yes |
| "remind me Friday at 3 to pay rent" | A calendar event that notifies your phone | Yes |
| "remind me to email Alex" (no time) | Adds it to Dash | Yes |
| "what reminders do I have" | Lists the popups still to come, each with Cancel | Yes |
| "add toothpaste to Buy" | Adds it to Dash | Yes |
| "I bought the toothpaste", "remove toothpaste from the buy list" | Ticks it off in Dash, asking which one if several match | Yes |
| "what's my schedule tomorrow" | Shows it from Dash | Yes |
| "show me my buy list in the browser", "open it in Dash", "open Dash" | Opens the web page instead of showing a card: the list you name, the one just shown, or Dash | No |
| "copy text" | Opens a snip and copies the text in it, read on this PC | No for "copy text" or "copy the text" |
| "explain this", "summarize this", "translate this", "draft a reply" | Answers from what's on screen, with a Copy button | Yes, with the screenshot |
| "where should I click to go to my config", "where's the export button" | [Circles the button](#where-to-click) and says what to click | No for these forms, but Sonnet gets a picture of the window |
| "how do I change the units here" | The same | Yes, then Sonnet gets a picture of the window |
| "tell me a joke" | Shows one, with a Copy button. Skips the last ten it told | Yes |
| "add the item on screen to Buy" | Reads the item from the screen and adds it to Dash | Yes, with the screenshot |

Clicking the tray icon opens the bar too. Its right-click menu has **Edit** (bookmarks, shortcuts, app nicknames, Discord names and corrections), **What can I say?** and **Start with Windows**.

**Not possible yet:** sending or searching email, controlling things inside apps other than tabs, moving or deleting calendar events, and shutting down. The bar says so and logs the request.

## What can you do?

The card has eight examples: three that are always there and five picked at random from different areas. Clicking one puts it in the bar to edit or send; nothing runs until you press Enter. Wispr Flow isn't started. **Shuffle** swaps the random five for others and rewords the three, and **See everything** opens [demo.html](demo.html). Looking at the card leaves "undo" and "again" as they were.

The examples are in `phrases.py`, grouped by area. To add a feature, add a tuple of its wordings to `BANK`; the card shows one of them. Try each new wording in the bar first.

## Using it

**To speak,** tap the hotkey: the bar opens and starts Wispr Flow. Stop it with a second tap or its own shortcut, and the text is sent as soon as it arrives. Wispr Flow is cancelled whenever the bar closes, and when you send something by typing or clicking instead: what it heard is dropped, and no other window gets the Esc that does it. Turning a shortcut on leaves it listening, so you can say the rest. When Wispr Flow isn't running, the bar just opens.

**Short commands** don't wait for Wispr Flow, which often isn't listening yet when you say one. While the bar is open, a small model on this PC also listens for a fixed list of about 150 phrases. Say just one, stop, and it runs without a second tap; Wispr Flow is dropped.

| Kind | For example |
| --- | --- |
| Media and volume | "pause", "next", "volume up", "mute", "faster", "go to the video", "pause my YouTube Music", "resume my music" |
| Screen | "night light on", "turn off the night light", "toggle night light", "brighter", "brightness down" |
| Windows | "minimize", "full screen", "snap left", "put this on the right", "move this to my other monitor", "pin this", "go back" |
| Desktops | "next desktop", "switch to desktop two", "move this to the next desktop" |
| Cards | "to do", "schedule", "buy list", "what's playing", "clipboard", "copy text" |
| PC | "my PC", "PC usage", "CPU", "GPU", "memory", "what's using my RAM", "battery", "storage", "PC specs" |
| Apps | "open Discord", "open Spotify", "open Notepad", "open Settings", "open Brave", "open Wispr Flow" (also heard as "open Whisper", "open Whisper Flow" or just "Whisper Flow"; "Discord" works without "open" too) |
| Discord | "check Discord", "Discord messages" |
| AI usage | "AI usage" or just "usage", "Claude usage", "Codex usage", "Antigravity usage", or just "Claude", "Codex" or "Antigravity" |

Nothing on the list closes, sends, saves or deletes. A longer sentence is left to Wispr Flow, but stopping for a fifth of a second after "next" already runs it. "Pause", "play", "resume", cards and apps wait for half a second, so "pause, my YouTube Music" or "to do, email Alex" said with a short stop still reaches Wispr Flow. Over loud music they may not be heard; the others are. It's all ignored once there is text in the bar, a shortcut is on, or you're correcting something. It uses the laptop's Intel Microphone Array if there is one, otherwise the default mic, and lets go of it when the bar closes or something is sent.

**Before you type**, the bar offers **Today** (the schedule), **Todo**, **Media** (what's playing), **AI** (usage rings), **PC** ([how busy it is](#pc-stats)) and **Copy text** buttons, your last three distinct successful requests, with your [shortcuts](#shortcuts) on a line at the bottom, the letters to type in blue (**Buy** works but isn't listed). When there are older requests, **Show more** expands Recent to six. **Show less** brings it back to three.

You can type as soon as the bar appears. While a request runs, the white arc speeds up and stretches, then slows down and shortens. It repeats until the result arrives, so its length doesn't tell you how much time is left. A loading card starts as wide as its answer will be when the app can tell from the request, so it only grows taller. Requests that need Haiku start small and widen. An answer is never narrower than its loading card. These animations run even when Windows animation effects are off.

Buttons, chips and rows light up under the pointer. Press and release on the same control to use it. Drag away before releasing to cancel. If search results change while you're pressing a row, the click is cancelled.

**Choosing several.** On the lists for closing tabs or windows, ticking off notes and moving windows, a click on a row still does just that one. To take several, click their checkboxes, Ctrl+click the rows, or Shift+click for a range. While anything is ticked, a click on a row ticks it too, and the blue **All** button becomes **Close 2 selected** (or **Tick off**, or **Move**). Past five matches, only closing tabs takes all of them with **All**; the others take the ones listed. The timers card's **Hide all** is blue too.

Use **×** at the top right to dismiss a result without choosing anything. A file card shows **parent folder › filename** on each button. Long names shorten in the middle to keep the extension visible. Click anywhere on the row to open that file. Small buttons beside the pin appear when they apply, and hovering one shows its name: the **flag** (Wrong) lets you correct the action, the **curved arrow** (Undo) takes it back, and the **window** (Wrong app) picks another app. Every error has a **copy** button there, which copies its message and leaves the card up.

**Lists.** What was just ticked off, added, closed or removed has a green check beside each. When one request does different things, each has its own small heading, as does each day of a schedule.

**Pinning.** Cards with something to read (lists, answers, files, events) have a pin beside the **×**. A pinned card goes to the bottom-right corner, even from the middle, and stays until you unpin or close it: no timer or Esc closes it (saying “dismiss” just after pinning does), and neither do its Copy, file and other buttons. New answers stack above it, and a full column starts another to its left. A button that returns a new version of the same list updates the pinned card; other results get their own card, so a pinned list can go out of date. After unpinning, the card goes 3 seconds later, or 3 seconds after the mouse leaves it. File results listed in the bar have the pin beside **FILES**. Pins don't survive quitting the app.

**As you type**, it shows matching apps right away and matching files after about 1-2 seconds. The highlighted row is what Enter runs. "Ask" sends your words to be worked out, by Haiku if needed.

| Key | Does |
| --- | --- |
| Enter | Runs the highlighted row |
| Up, Down | Moves the highlight |
| Alt+Space again | Stops or restarts Wispr Flow. Closes the bar if Wispr Flow isn't running or an answer is on its way |
| A shortcut's letters or word, then Space or Tab | Turns the [shortcut](#shortcuts) on. Backspace at the start turns it off |
| Esc, or clicking another window | Closes the bar. After you've sent something, clicking away moves it to a card in the corner and it carries on |
| Ctrl+Backspace, Ctrl+Delete | Deletes a word |

**Where the answer shows** depends on whether the request needs Haiku. If it does, its loading card and answer appear in the bottom-right corner, except file results, which are listed in the bar. Otherwise an answer within 3 seconds replaces the bar, and a slower one appears in the corner. For cards that are usually ready at once (what's playing, sums, help, clipboard, RAM, windows, reminders and volumes), the bar waits up to 0.15 seconds, then joins with its suggestions into one shape that resizes straight into the card over 0.1 seconds, with no loading card in between. To-dos, the buy list and the schedule open the same way once Summon has them (see below). If you open the bar again before an answer comes, the answer goes to the corner. A simple confirmation that replaces the bar stays for **1 full second after the animation finishes**. Cards never take keyboard focus.

**To-dos, the buy list and today's schedule** are fetched from Dash when Summon starts, and again when you open the bar if they are over 5 minutes old, so their cards open at once. Each card then checks Dash and changes in place if something is different, unless you've already ticked something on it. If Dash can't be reached, it says what time the list is from. Other lists you've asked for that day open the same way. Changing a note from Summon clears them all. They are kept in memory only, never on disk.

Opening the bar also connects to Anthropic, so a request that needs Haiku doesn't wait for that. It sends no key and nothing you said, and costs nothing.

**How long it stays.** Cards go quickly; pin what you want to keep. Resting the mouse on one keeps it open until 3 seconds after you leave it. A card that opens under the mouse doesn't count until you move.

| Card | Stays |
| --- | --- |
| Battery, storage, brightness, current mic or speaker, one app's volume, copied text | 3 seconds |
| PC usage, RAM, CPU, GPU, specs, schedule, to-dos, timers, volumes, clipboard, windows, mic or speaker list, an added event | 10 seconds |
| Written answers, jokes, Muse, Discord messages | 3 seconds plus 1 per 4 words, from 5 to 30 |
| Files, and lists that ask which one | 20 seconds |
| What's playing | Pinned, until 10 seconds after [there is nothing left to control](#what-is-playing) |
| Most problems | 8 seconds |
| "What can you do?", a Discord message that wasn't sent | 30 seconds |

In the corner, anything but a simple confirmation or copied text stays at least 8 seconds, since you may not be looking when it comes.

**Clearing a card where the bar was.** Press Esc, which the app behind doesn't see, or click anywhere else. A written answer moves to the corner when you click away, and the rest close. In the corner, Esc closes only written answers and "What can you do?", and the app in front gets it too.

**Say “okay”, “close”, “got it” or “dismiss”** to close the newest result, in the center or corner, or **“pin that”** and **“unpin”** (alone or with “that” or “it”; “on pin” and “one pin” count too) to pin and unpin it, **“undo”** to press its undo arrow, or **“wrong”** (or “that's wrong”) to correct it. The pin changes so you can see it was heard, and hovering it, another of those buttons or the **×** tells you the words. Windows listens locally for up to 10 seconds from when the result first appears, even as it moves to the corner, and each pin or unpin starts another 10. After that the microphone is off, even while the card stays pinned, so use its buttons. “Okay” doesn't close a pinned card. In the open bar, “pin that” still means the front window. For “okay” it accepts tentative matches too, so similar sounds may close the card. Closing or replacing the card or opening the bar ends that session. The app saves no audio. Speech can only close, pin, unpin, undo or correct that result. It can't click another button, dismiss a due reminder or cancel a timer. This uses the Windows English (US) speech recognizer and the default microphone.

For recognised media controls, the bar stays in place while the key is sent. For play/pause and next/previous, the results fold up as the bar shrinks into the confirmation over 100 ms. There is no loading wheel for these controls.

**No card** for successful web searches, opening a website, setting the volume, brightness, Night light, mute, lock, sleep or hibernate. You get a card if the action fails or has a correction to report. To correct a request with no card, use **Fix** in the bar.

**Sounds** mean “look over here”, so a success makes none when it shows within 1 second where the bar was, or when you click a button on a card. Spoken and typed requests work the same way. You still hear one for anything slower, anything that lands in the corner, every failure, and what comes by itself (reminders, agents, Discord, prints, finished fixes). Volume changes and mute always play it, so you can hear the new level.

For requests with "open", "find", "show" or similar words, the bar stays open until the answer is ready, because you may need to pick a file.

**Several windows of one app:** it goes to the one you used last. If you're already in that app, it goes to the one before.

## Windows

A name is matched to an app first (using your nicknames), then to window titles, so "paper" finds a document with that in its title. With several matching titles, the card asks which. An app with several windows means the one you used last.

"This" is the window you were in when you pressed the hotkey. A window moves on the screen it is already on, unless you name one: **left**, **right**, **main**, **second** or **other** monitor ("Brave on the left of my main monitor"). A screen said once covers the other windows in the request. Two or more windows tiled together with no screen named go to the screen you are on. Sent to another screen with no side, a window keeps its shape there: full screen stays full screen, a half stays a half.

Moving a window from another virtual desktop to a side or screen brings it to the current one. Windows run as administrator can't be moved.

"Close" presses the window's X, so an app such as Wispr Flow goes to the tray and keeps running.

## Audio devices

"Output" is what you hear, "mic" or "input" what records you. Ask for the one in use ("what's my current output device", "which mic am I using"), the connected ones ("what audio output devices are there", "list my mics"), or the level ("what's my volume", "check my mic volume", "is my mic muted"). A list has a button per device, which switches to it.

Switching ("use my headphones", "switch output to the monitor", "use the webcam as my mic") makes the device the default for everything, calls included. Name it by a word in its Windows name, or by headphones, headset, earbuds, webcam, monitor, TV or laptop. If several fit, the card asks which. If Windows had a different device for calls, cards show it too.

"Mute" alone is still the speakers. "Mute my mic" mutes the default mic and the one calls use. It's Windows' mute: an app such as Zoom has its own button, which this doesn't see or change. Setting a mic level above 0 unmutes it.

## App volumes

This is Windows' volume mixer. An app is listed while it has sound open, with **(playing)** on the ones making sound now. Clicking one mutes or unmutes it, and the card stays up with the new state. The PC stats and what's playing cards change in place too.

Muting Discord means you stop hearing it. Your mic stays on. "Mute YouTube" mutes the whole browser, because Windows only knows the browser. "Up" and "down" move by 20. Windows remembers an app's level after it closes.

## Brightness

With no screen named, it changes all of them. Name one with left, right, main, second, other or laptop. "Dim" and "brighter" move by 20.

The laptop's own screen always works. Other monitors are told over the video cable (DDC/CI), which can be turned off in the monitor's own menu; the card says when one doesn't answer.

## What is playing

[The media card](media.md) has a picture, all the phrases and how it works.

This covers any app that shows up in Windows' media controls, such as Spotify or a video in the browser. With several, it takes one that is playing. The card has previous, play or pause, and next, with skips of 5, 10 and 30 seconds beside them. Each skip forward is right above the same skip back. Scrolling anywhere on the card skips too: down for 5 seconds forward, up for 5 back, sent as one skip when you stop. A small mouse at the top right says so, and shows how far you went while you scroll. Click the timeline to jump anywhere; pointing at it shows the time you'd land on.

Click the title to go to the window it plays in, and in a browser to its tab, even on another desktop.

The card follows along when you pause or change video in the app itself. It opens pinned in the corner, and asking again uses the same card. When there is nothing left to control, it unpins itself and closes 10 seconds later, unless something plays before then. Something paused keeps its card. If something doesn't work, the line under the title says so for a moment. This card doesn't listen for “okay” or “undo”, since the microphone hears the video too. Buttons for things the app doesn't allow, such as skipping in a live stream, are dimmed.

**Speed.** For a browser there is a row for the speed: **−** and **+** go by 0.25, from 0.25× to 3×, beside 0.5×, 1×, 1.5× and 2×. Windows can't change a browser's speed, so the [Summon extension](muse.md#video-speed) does it in the page, on any site. The row is dimmed when it can't find the video. It can't change while Muse is answering a question.

Plain "pause", "next" and "previous" still press the media key, so they're instant. Name one to [pause just that](media.md#by-voice), like "pause my YouTube Music".

## PC stats

The memory, CPU and GPU cards show the percent in use large, with a bar and up to six apps under it. RAM by app adds up all of an app's processes and counts only memory that is its own, so it can differ a little from Task Manager. The line under it is memory Windows has compressed: when RAM runs low, it squeezes what idle apps hold instead of moving it to the drive. It belongs to those apps, but Windows doesn't say which. CPU is measured from when you opened the bar, so the card comes at once, as a share of the whole processor. The refresh icon and the buttons measure over the next 0.7 seconds instead, and so does asking less than 0.7 or more than 30 seconds after the bar opened. GPU is measured over the same time and works with any brand. A GPU has separate parts for 3D, video and copying that work side by side, so like Task Manager it shows the busiest one, and the apps can add up to more than the total. The GPU card also names the graphics card and says how much video memory is in use. If Windows doesn't report GPU use, the PC usage card leaves that line out. Storage is the drive Windows is on.

## Clipboard history

This is the same list as Win+V: the last ten different texts and pictures, with a small view of each picture. They show on the card but aren't logged or sent to Haiku. A password you copied can show up there, unless your password manager keeps it out of the history.

## Virtual desktops

Desktops are numbered from the left, as in Task View: "desktop 2", "my second desktop", "next", "previous". "The other desktop" works for moving and switching when there are exactly two; for "what's on my other desktop" it means all but yours.

Moving a window away doesn't follow it: a card says where it went. With several windows of an app, name one ("VS Code recipes"), or it takes the one you used last that isn't there already. "Undo" moves it back, or switches back. Switching to a window on another desktop, from any card or by saying the app's name, goes to that desktop.

Desktops aren't created, closed or picked by their names. A window you've set to show on all desktops isn't moved. Windows has no public way to do any of this, so it relies on `pyvda`, which a Windows update can break; the card then says Windows wouldn't do it.

## Tabs

Only Chrome, Brave, Edge, Firefox, Vivaldi and Opera tabs can be named, and only by title: the address of a background tab can't be seen. Each tab's own close button is pressed, so your window doesn't change. Pinned tabs have no button, so the card says they were left open.

"Close this tab" presses Ctrl+W, also in VS Code, Notepad, Explorer and Terminal. "Close all tabs" closes the browser window, or every editor in VS Code. The card's undo arrow and "undo" press Ctrl+Shift+T.

## Git and terminal

Only plain pull, push, fetch, status and log run by themselves. Any other command, such as a commit, an install or a new branch, is typed into a new Windows Terminal window (PowerShell) and waits for your Enter.

- **Which project:** the one you name, or the VS Code window you were in when you opened the bar. It knows folders that have been open in VS Code. If the name was misheard or Haiku guessed it, a button asks first. Picking the project for a misheard name saves it in `project_names.json`, so it won't ask again. Alerts from chats started before a project folder was renamed use the same file to find its new name.
- **Pull** only adds GitHub's commits on top of yours. If it would overwrite work you haven't committed, nothing changes and the card lists the files. "Undo" takes a pull back, unless you've since changed the same files or committed.
- **When you and GitHub both have new commits**, it tries the merge without touching your files. If it would conflict, the card lists the files with **Open in VS Code**. If not, **Merge them** does it.
- **Push** never forces and can't be undone. It pushes the current branch, only to the branch of the same name.
- **The card** after a pull, push or fetch shows only the 3 newest commits, a line each. "git log" lists them in full.
- **Status** goes by the last fetch, so "git fetch" first shows what is new on GitHub.
- **Signing in:** Summon never asks for a password. If GitHub wants one, the card opens a terminal with the command typed.

## Answers

Plain sums and unit conversions ("what's 1,200 divided by 8", "square root of 144", "100 f to c") are worked out on the PC without Haiku. Sums said in other ways go to Haiku, which writes the formula for Python to work out, so the arithmetic is still right.

Haiku chooses between answering and searching: a fact that doesn't change is answered, anything current or local (weather, prices, news) opens a browser search, and "search ..." or "google ..." always searches without asking it. Facts can be wrong: press **Search** to check.

## Timers and reminders

A new timer or reminder shows as a card in the bottom-right corner for 5 seconds (a timer with its time left large, when it rings and a progress bar), then shrinks to a small pill with just the time left or the reminder's time (and "+1" for each further one). Point at the pill to open the card again, with **Cancel** for each and one **Hide** (or **Hide all**). Digits keep their places as the time ticks. If Haiku set it, the card also has **Wrong**.

Hidden ones leave the screen but still go off. Hovering the tray icon lists everything still to come, and the bar shows the next four above your recent requests, with **Cancel**; click one to put them back on screen. A reminder more than 12 hours off, on another day, shows only there. Timers survive a restart, like reminders.

## 3D printer

Optional read-only status and print watching for a Bambu Lab printer on your local Wi-Fi. It turns on automatically when a printer is paired in Bambu Studio (or configured in `connectors.json` / env vars), and stays hidden otherwise. To turn it off manually, add `"printer": false` to `connectors.json`.

- **Status:** "how's my print", "printer status", "is my print done" or "what's printing" shows the printer's state. During a print, time left is large, with the finish time beside it (not while paused), a progress bar and one line with the file and layer (or the current stage). Otherwise it lists the last print and nozzle/bed temperatures. Errors and HMS warnings show underneath. Only fields reported by the printer are shown.
- **Watching:** "tell me when my print is done" (or **Notify when done** on an active print card) puts it in the waiting pill and pops up on finish, failure, pause or error. **Open** launches Bambu Studio.
- **Read only:** the only message sent to the printer is Bambu's `pushall` status request. Your access code is never logged, cached, displayed or sent anywhere else.
- **Optional connectors:** `connectors.json` (gitignored) can enable or disable optional connectors (`true`, `false`, or `{"enabled": true, ...}`). For a printer without Bambu Studio installed, set `serial`, `access_code`, and optional `ip`/`name`.

## Small fixes

Optional connector for handing off small code fixes to Claude, Codex or Antigravity CLIs in isolated git worktrees. It turns on automatically when at least one CLI is installed, and stays hidden if none is found or `"fixes": false` is set in `connectors.json`.

- **Isolated copy:** each fix runs in a detached git worktree under `%LOCALAPPDATA%\Summon\Fixes`, so your real working tree is untouched while the agent works.
- **Circle what you mean:** when your words point at the screen ("this", "here", "looks", "let me circle it"), it freezes as it was when you pressed the hotkey, so a menu that has closed since is still there. Circle one or more things; it sends 1.5 seconds after you stop. A click sends the picture without a circle. Esc or a right click cancels the fix. Without such words it starts straight away, with no picture.
- **What the agent sees:** the window that was in front, once clean and once with your circles, and where they are. If you circle something outside that window, the whole screen. The pictures go to that agent's company, and are deleted from this PC as soon as it is done.
- **Model:** Claude does it unless you name another agent, on Sonnet 5.6 at medium effort. "Have Opus fix ..." or "... with Opus" uses Opus 5.6, also at medium. Codex and Antigravity use their own settings. The names are at the top of `fixes.py`.
- **Review first:** when it finishes, the popup says what changed in one line, which is also the commit message, and anything the agent wasn't sure of. Click that line, or the "1 file, +3 −1" under it, for the diff under the agent's own explanation.
- **Buttons:** **Commit & push**, **Commit**, and behind **•••** **Keep** (leaves it uncommitted) and **Discard**. The blue one is always one that should work now:
  - A push sends every commit GitHub doesn't have, so it says "(+2)" if two others would go too. If there are more by the time you click, it commits and asks first.
  - It is **Commit** when the branch can't be pushed: it isn't on GitHub yet, or GitHub had newer commits at the last fetch.
  - It is **Keep** when you have your own uncommitted edits in the same file, aren't on a branch, or a merge is under way.
  - It is **Open copy** when the agent stopped early or ran for an hour, which is the limit. The card has a **Stop** button until then.
- **Safe with your work:** it checks with `git apply --check` before modifying your repo and refuses on conflicts without touching your files. A commit holds only the fix's files, not what else you changed or staged. Your hooks run; if one refuses, the fix is kept uncommitted. Nothing force pushes. The agent itself never commits or pushes.
- **Undo** takes back a kept or committed fix, until it is on GitHub or has commits after it.
- **After a restart:** unfinished running workers are stopped when Summon quits; finished unreviewed fixes stay on disk and appear under `"show my fixes"`.

## Undo and again

**Dash lists** on a card can be worked from it. Click a row or its box to tick it off, and again to bring it back (as a copy, like Dash's own Undo). The arrow button at the top, or saying "open in browser" while the card is listening, opens the same list in Dash, which also shows the items past the first 10. Schedule cards have the button too; their rows aren't clickable. Today's starts with the time left in the current block, or the time until the next one. It doesn't count down while the card is up.

"Undo" covers only the latest request: window moves, desktop switches, git pulls, pinning, volume and media keys, the mic, switching audio devices, app volumes, brightness, skipping in what's playing, Night light, closed tabs, added events, reminders, timers, print notifications, and notes added to or ticked off in Dash. A ticked note comes back as a copy, as with Dash's own Undo. Closed windows can't be undone. "Again" repeats the latest request that did something.

## What "this" means

"On screen" means the screen, and "clipboard" or "what I copied" means the clipboard. A bare "this" means the screen for calendar events and questions ("explain this"), and the clipboard for everything else. An event with no day said also means the screen. A title starting with "??" means the day, time or place may be wrong; the card and the event say why. If it could be one of 2 or 3 things, the card asks which, with a button for each, and stays 20 seconds. The event is already added, so you can ignore it; picking one corrects it and removes the "??". Times in another time zone are converted to Toronto time. The clipboard is read only when your words point at it, and only calendar events send its text to Haiku.

The screen is the whole monitor you were on, as it looked when you pressed the hotkey. It stays in memory, and is sent only if the request needs it.

## Asking Muse

Use either name at the start or end of your question. "Ask Arlo when the next train leaves", "Arlo, when is the next train?" and "When is the next train, Muse?" all go to the same Muse chat. The single letter `m` works only at the start.

Keep one signed-in Muse tab open in Brave. Its window can have focus or sit on another Windows desktop. If the tab is hidden, Summon wakes it without moving the window, and Brave briefly shows a debugging bar. For best results, keep Muse selected in its own window. The request goes to the chat currently open there. Check the chat and clear any draft or attachments first.

Summon sends the question with a formatting instruction so it can identify the reply. It leaves out screenshots and clipboard contents. The question and reply stay out of Summon history, so "again" will skip them. Muse keeps its own conversation.

One request can run at a time. **Muse replied** means a response appeared. Check the result in Muse for tasks like sending an email. If a reply takes more than a minute, open Muse to check for it. If Muse says "Still sending", bring its window forward to check delivery. Summon never resends automatically. See [setup, troubleshooting and how replies are matched](muse.md).

## Discord

Works while Discord is running, minimized or not, with the SummonLink plugin on. It covers your DMs, friends and group chats, plus any server channel you give a short name.

**Sending.** "Tell Alex I'm running late" shows a card with the real chat, such as **To Alex (@alex99)**, and the exact words. It sends after 5 seconds. **Cancel**, the **×** or saying "undo" in the bar stops it. The card has its own place in the corner, so asking for something else doesn't replace it.

- A name has to match a nickname, display name, username or group name. Spaces, dots and underscores don't matter, so "tell Eric Rosen hi" reaches `eric_rosen`, and the longest name wins. If several match, or one is only close, the card asks and nothing is sent until you click one.
- The arrow on the **Sent** card, or "undo", deletes the message from Discord. They may have seen it already.
- "Again" never resends. If the connection drops while sending, the card says it may have gone through. Check Discord before trying again.
- One message to one chat per request.

**Checking.** One person or group shows what's new, up to 10 messages. "Is there anything new?" covers everyone, showing the 5 latest DMs and group chats with something new. Servers, bots and muted chats are left out. You can still ask for one by name. Nothing is marked as read. "Nothing new" means it looked; if it couldn't, the card says so. Messages already opened on your phone or in Discord don't count as new.

**Typing it.** `d` then Space lists the people and groups you talked to last, and matches as you type a name. Tab puts the selected one in the bar, so everything after that is the message. Enter with no message shows what's new from them, and Backspace at the start goes back to the list. When a name could be several people, each gets a row with their username, newest chat first, and Enter sends to the selected one. Dictated words wait for your Enter in that case.

**Show in Discord.** The arrow at the top of any Discord card, or saying "show in Discord", switches to Discord (starting it if it's closed) and goes to the chat the card is about. Opening a chat there marks it as read.

**Short names.** Right-click the tray icon, choose **Edit › Discord names** and add a line for each. The value is a username, or a channel's link from **Copy Link** in Discord.

```json
{
  "lab": "https://discord.com/channels/123456789/987654321",
  "boss": "alex99"
}
```

Messages and names stay out of `bar.jsonl`, saved corrections and what Haiku picked before. The wordings above never leave the PC. Looser ones ("let Alex know I'm late") go to Haiku, which sees your words but never a received message. If Haiku can't be reached or picks another tool, your words are logged like any other request.

Summon sends only what you ask for, once.

**How it connects.** BetterDiscord plugins can't be called from outside, so the plugin keeps a request open to a small server in Summon on `127.0.0.1`, and the reply to it is the next job. The port and a secret key are in `%LOCALAPPDATA%\Summon\Discord\link.json`, new each time Summon starts. Web pages are refused. A Discord update can break the plugin; the card then says what is missing.

## Asking an agent

"Ask Claude ...", "ask Codex ..." or "ask Gemini ..." fills your question into that agent's box in VS Code and never sends it. It goes in a new chat unless you say "in this chat" ("ask Codex in this chat ..."; "the same", "the current" and "the open" chat work too), which uses the one that's open. If the box already holds a draft, the card offers Replace, Append or Cancel. "Sonnet", "Opus", "Fable" and "Haiku" mean Claude, and "Astra" and "GPT" mean Codex; this doesn't switch models. Add "in <project>", before "ask" or after the agent's name, to pick the window; otherwise it's the one you used last. A screenshot goes with it only if the question says "this", "that", "these", "those", "here", "error", "look", "see", "screen" or "screenshot", and the thumbnail's x leaves it out. Quotation marks around the whole question are removed.

## Copying and asking about the screen

"Copy text" uses Windows' own text recognition, so the picture never leaves the PC. It's very good on ordinary text, including small or light-on-dark. It's poor on code: short lines and underscores go missing.

An answer card shown where the bar was glides to the corner after 5 seconds, unless the mouse is on it or it is about to close. It closes [by its length](#using-it) (not while the mouse is on it), or sooner if you press Esc or Copy, close it, or run another request. It never takes keyboard focus, and scrolls with the mouse wheel. **Copy** copies the whole answer and closes the card; a drafted reply is never sent for you. Text in the screenshot is treated as something to read, not as instructions.

## Where to click

Ask "where's the export button" or "where should I click to go to my config". Summon looks once at the window in front, circles the button, and a card in the corner says "Click the gear, then Preferences". You do the clicking. If it takes more clicks, ask again on the next page. It takes about 2 seconds, or 3 to 4 when Haiku works out the request first, and costs under a cent.

- **The circle** lets clicks through and never takes focus. It goes away on a click, Esc, when its card closes, when the window moves or another comes to the front, or after 15 seconds. It doesn't follow scrolling. Cards move out of its way.
- **The card** stays after your click, so you can read the next step. What comes after the first click is a guess.
- **No circle:** if nothing in the window does it, the card says so, often with where to look. If the window moved while Summon was looking, there is only the card.
- **What is sent:** a picture of the window in front, as it was when you opened the bar, without Summon's own cards. It isn't saved, and the log leaves out what the card said.
- **If you name an app** ("how do I get to dark mode in Word"), it searches the web instead.

How it works, and what was tested: [where-to-click.md](where-to-click.md).

## Shortcuts

Type a shortcut's letters or its word, then Space. The bar shows its name, and whatever you type next goes there when you press Enter, without Haiku.

| Letters | Or the word | Does |
| --- | --- | --- |
| `t` | "todo", "to do" | Adds to Todo in Dash |
| `b` | "buy" | Adds to Buy in Dash |
| `s` | "search", "google" | Searches Google. "search youtube " moves on to YouTube |
| `yt` | "youtube" | Searches YouTube |
| `gm` | "maps", "google maps" | [Google Maps](#google-maps): "to Union by transit" is a route, and anything else is a place |
| `m` | "muse", "ask muse", "arlo", "ask arlo" | Shows the Ask Muse chip. Type the question and press Enter to send it |
| `d` | "discord", "dm" | [Discord](#discord): Enter shows anything new. A name shows what's new from them, and a name and a message sends it, with the same popup |
| `fx` | "fix" | Hands off a [small fix](#small-fixes), however you word it. Without a project's name it uses the VS Code window in front, or asks. Hidden when small fixes are off |
| `f` | "files" | Finds files and folders by name, listing matches as you type |

- Before you type, the bottom line shows each one with its letters in blue inside the name: the Y and T of YouTube. Google is listed as **Search**, and Todo as **Add todo**, since the **Todo** button at the top opens the list. If the letters aren't in the name, they get a small key in front.
- Clicking a shortcut before you type turns it on too, and you can then speak the rest.
- **Backspace** with the cursor at the very start turns it back into plain text: "yt ". It stays plain until you retype it.
- After a whole word, the list also offers your full words, in case you meant something else. "google chrome" still opens Chrome, "buy list" shows the list and "search this" searches for what you copied.
- Windows voice typing puts words in one at a time, so saying "search" or "todo" first turns the shortcut on. Wispr Flow's text arrives all at once and is sent as it is.
- Notes are saved word for word, so "Friday" stays text. For anything with a time, use the bar normally.

To change them, right-click the tray icon and choose **Edit › Shortcuts** (`shortcuts.json`). Changes work as soon as you save. Each one has a `name` and one of these:

| | |
| --- | --- |
| `"add_to": "Bring"` | A Dash category |
| `"url": "https://www.amazon.ca/s?k=%s"` | A website's search page, with `%s` where the words go |
| `"maps": true` | Google Maps, for a route or a place |
| `"find": true` | File search |
| `"muse": true` | Ask Muse |
| `"discord": true` | Send and check Discord messages |
| `"fix": true` | Hand off a small fix |

The name turns the shortcut on as a whole word. Add more with `"words": ["look up"]`.

A site's name also works in a sentence: with one named Amazon, "search Amazon for a desk lamp" goes straight there. If the file has a mistake, a card says so the next time the bar opens.

## Bookmarks

Say or type a bookmark's name, with or without "open", and its website opens without Haiku. Only the whole name counts: "google drive shaft repair" is still a search.

- **Built in:** Google (Drive, Docs, Sheets, Slides, Gmail, Calendar, Photos, Maps, Meet, Keep), ChatGPT, Gemini, the Claude website, YouTube, GitHub, Quercus, Acorn, Outlook, Dash, Weather, Amazon, ECE Pathmaker, and new Google Docs, Sheets and Slides.
- **Localhost:** "localhost" is port 3000. "localhost 5127", or any other port, works too.
- **Apps with the same name:** the bookmark wins. "Claude" is the app, and "Claude website" or "Claude in my browser" is the site.
- **Add one:** copy the link, then say "bookmark this as circuits notes" or "save this link as circuits notes". "Undo" removes it. A name you already use opens the new link instead.
- **Change them:** right-click the tray icon and choose **Edit › Bookmarks** (`bookmarks.json`). Each line is `"Google Drive, Drive": "https://drive.google.com"`, with other names after commas. Changes work as soon as you save. Once the file exists, it is the whole list.

Haiku sees the names, not the addresses, so it can work out other wordings.

## Google Maps

Opens Google Maps in your browser with the route or place filled in.

- **Routes:** "directions to", "navigate to", "how long does it take to get to", "how far is it to" and "how do I get to". Add "from Bahen" to start somewhere else; otherwise Google starts from where you are.
- **How you travel:** "by transit", "by car", "walking", "by bike", or in the question: "how long to walk to Robarts". Without one, Google picks.
- **Places:** "maps ramen near campus", "map of Toronto" or "show me Kensington Market on the map".
- **Typed:** `gm` or "maps", then Space, then "to Union by transit" or "ramen near campus". "maps" and Enter just opens the site.
- **What you copied:** "directions to this" goes to the address you copied.
- **Times are left out.** Google's links can't take a time to leave or arrive, so set that on the page.

"How do I get to" with no way to travel goes to Haiku the first time, because it could be about a setting or a level in a game.

## Reminders

A popup stays in the corner until you dismiss it, offers **Snooze 10 min**, and never takes keyboard focus. Waiting ones are saved in `reminders.json`, so they survive a restart; one that came due while the app was closed shows at the next start, marked late. They only pop up while the tray app runs and the PC is awake.

On a "Modern Standby" PC, "sleep" turns the screen off, which puts it into standby.

## How it learns app names

1. You say "vscode". No app has that name, so Haiku picks Visual Studio Code. This takes a few seconds.
2. The app opens, and `vscode → Visual Studio Code` is saved in `nicknames.json`.
3. From then on "vscode" opens it right away, without Haiku.

If the guess is wrong, click the **Wrong app** button at the top of the card and choose the right one. Esc forgets the guess without saving another. Choosing a lower app from the list also teaches it: that app comes first for those words next time.

To see or change everything it learned, right-click the tray icon and choose **Edit › App nicknames**.

A program beats a pinned folder with the same name, and where both "Blender" and "Blender 5.3" are installed, "Blender" opens the newest.

## When it gets one wrong

Say "no, I meant my to-dos", press the **flag** on the card, or click the **flag** beside a recent request and say what you meant. **Wrong** and **Wrong app** only show when Haiku picked the action; for anything that ran without it, use the **flag** in Recent. Haiku picks again. Something unrelated just runs, and Esc drops it. To retry or tweak a prompt without saving a correction, press the **pencil** (Edit prompt) beside the **flag** on a recent request — both **Edit prompt** and **Wrong** pre-fill your original words highlighted with Wispr Flow listening (speak to replace and send, or click / arrow / type to edit). The latest failed request also stays at the top of Recent (**Failed**), and **Tab** on any Recent row loads it to edit.

- After "undo" or "again", "no, I meant" corrects the request before it. After a Discord message, it is a new request.
- When the new action works, the card says it saved what you meant, with **Undo save**.
- The same words then run without Haiku, unless the action has a date or free text (a search, a note). Those, and similar words, use the latest 30 pairs as examples for Haiku.
- The wrong action isn't reversed. The card says what was left in Dash or an agent's box.
- To see or change what's saved, right-click the tray icon and choose **Edit › Corrections** (`corrections.json`).
- Put course codes and names that dictation mishears in `words.txt`, one per line.
- `.venv\Scripts\python scripts\replay_corrections.py` asks Haiku for each saved phrase again, runs nothing, and lists what now comes out differently.

## Setup

1. Install the packages: `.venv\Scripts\pip install -r requirements.txt`
2. Install Everything, then its command-line tool: `winget install voidtools.Everything.Cli`
3. Put `ANTHROPIC_API_KEY` and `DASH_API_KEY` in `.env`.
4. In Vercel, open quick-notes → Settings → Environment Variables, save the same Dash key as `DASH_API_KEY_BAR`, and redeploy. It's separate from Muse's `DASH_API_KEYS`, so changing one doesn't affect the other.
5. Run `.venv\Scripts\pythonw.exe tray.py`. To start it at login, put a shortcut to that in `shell:startup`.
6. Optional — [enable Muse in Brave](muse.md#enable-muse-in-brave).
7. Optional — for [Discord](#discord), install [BetterDiscord](https://betterdiscord.app), run `.venv\Scripts\python.exe discord_link.py --install`, and turn on **SummonLink** in Discord's settings under BetterDiscord, Plugins. Summon updates the plugin by itself after that.
8. Optional — for [short commands](#using-it) without Wispr Flow, run `.venv\Scripts\python.exe voice_commands.py --install`. It downloads a 40 MB speech model into `models/`.

For the first minute or so after starting, requests can be slow while the app list and the Claude library load.

## Settings

| Setting | Where |
| --- | --- |
| Hotkeys and mouse button | `HOTKEYS` and `MOUSE_BUTTON` in `bar.py` |
| Wispr Flow's shortcut, or `None` to not start it | `DICTATE` in `bar.py` |
| Seconds to listen for dismissal, or 0 to turn it off | `VOICE_DISMISS_S` in `bar.py` |
| Hear short commands without Wispr Flow, or `False` to turn it off | `LOCAL_COMMANDS` in `bar.py` |
| Which commands, which mic, and how much quiet ends one | `PHRASES`, `MIC`, `QUIET_MS` and `LONGER_MS` in `voice_commands.py` |
| How long the bar waits for a card that is nearly ready, and for which ones | `HOLD_MS` in `bar.py`, `nearly_ready()` in `router.py` |
| How long CPU and GPU are measured, and how old the reading from opening the bar can be | `SAMPLE_S` and `START_MAX_S` in `pcstats.py` |
| How long an idle connection to Anthropic is kept | `KEEP_OPEN_S` in `router.py` |
| Which Dash lists are fetched ahead, and how old they can get | `WARM` and `WARM_S` in `actions.py` |
| How long a request without Haiku has before it moves to the corner | `INSTANT_S` in `bar.py` |
| How quick a success has to be to make no sound | `SILENT_S` in `bar.py` |
| How long a quick success stays | `QUICK_CARD_S` in `bar.py` |
| When an answer moves to the corner | `DOCK_MS` in `bar.py` |
| How long cards stay | `ANSWER_S`, `LOOK_S` and `ASK_S` in `actions.py`, `CORNER_S` in `bar.py`, `LINGER_S` in `glass.py` |
| Seconds before a Discord message is sent | `SEND_S` in `discord_chats.py` |
| Shortcuts | `shortcuts.json`, or `DEFAULTS` in `shortcuts.py` for the built-in ones |
| Bookmarks | `bookmarks.json`, or `DEFAULTS` in `bookmarks.py` for the built-in ones |
| Examples on the "What can you do?" card | `phrases.py` |
| Rows shown before you type | `START` in `suggest.py` |
| Phrases that control the PC without Haiku | `SYSTEM_PHRASES` in `actions.py` |
| Model that answers about the screen | `ASK_MODEL` in `screen.py` |
| Model that finds what to click, and how long the circle stays | `MODEL` and `CIRCLE_S` in `pointing.py` |
| Snooze length | `SNOOZE_MIN` in `reminders.py` |
| Search engine | `SEARCH_URL` in `actions.py` |
| How dark / blurred the glass is | `_MAX_LIGHT` / `frost` in `glass.py` |
| How often the glass looks behind itself | `LiveBackdrop.EVERY_MS` in `glass.py` |
| Loading wheel speed and redraw interval | `_spinner_angles()`, `draw_spinner_arc()` and `SPINNER_MS` in `glass.py` |
| Examples that teach Haiku what to pick | `SYSTEM` in `router.py` |

## The code

| File | Does |
| --- | --- |
| `tray.py` | The always-running app: tray icon and menu |
| `bar.py` | The bar, the hotkeys, focus, and where cards go |
| `voice_dismiss.py` | Local Windows speech recognition for closing result cards |
| `voice_commands.py` | Hears short commands on this PC with a small Vosk model while the bar is open |
| `suggest.py` | The rows under the bar |
| `shortcuts.py` | Typed shortcuts, and searching a site by its name |
| `bookmarks.py` | Opens websites by name, and saves new ones |
| `maps.py` | Works out routes and places, and opens Google Maps |
| `phrases.py` | The examples on the "What can you do?" card |
| `muse.py` | Handles explicit Muse requests and runs as the extension’s Windows host |
| `discord_chats.py` | Works out Discord requests, matches names, sends and checks |
| `discord_link.py` | The local connection to the plugin in `scripts/discord/` |
| `router.py` | Decides what a request means, asks Haiku if needed, logs it |
| `actions.py` | What the bar can do: apps, files, web, PC controls, clipboard, calendar, reminders and Dash |
| `screen.py` | Snips part of the screen, reads text from it and answers questions about it |
| `pointing.py` | Finds what to click in the window in front, and draws the circle |
| `watch.py` | Shared job list and notification controls for prints and small fixes |
| `watch_cards.py` | The card, the pill and the popup for what it's waiting for |
| `connectors.py` | Enables or disables optional connectors via `connectors.json` |
| `printer.py` | Optional read-only Bambu Lab 3D printer status and print watching (`data/bambu.cert` for TLS) |
| `pen.py` | Circling something on a still of the screen, for a small fix |
| `fixes.py` | Optional small-fix handoff to Claude/Codex/Antigravity in isolated git worktrees |
| `nightlight.py` | Reads and sets Windows Night light in the registry |
| `brightness.py` | Reads and sets the brightness of the laptop screen and other monitors |
| `media.py` | Reads and controls what is playing, in any app |
| `pcstats.py` | CPU, GPU, RAM, battery, storage and specs |
| `ai_usage.py` | Standalone Claude, Codex and Antigravity usage rings plus agent done/needs-input corner alerts (done clears after 15 minutes, needs input after 30; none for the chat you're in, unless the PC has been idle 2 minutes; **Open** goes to the chat's own tab for Claude in VS Code, and to the window for the rest; yields when AI Usage Tracker is open) |
| `reminders.py` | Saved popup reminders |
| `memory.py` | What Haiku picked before, so the same words skip it |
| `corrections.py` | Saved corrections and the word list |
| `windows.py` | Finds, switches to and moves windows |
| `tabs.py` | Reads, switches to and closes browser tabs |
| `repos.py` | Runs git in your projects, and types commands into a terminal |
| `glass.py` | The frosted glass look and the result card |
| `emoji_dll.py` | Loads `lib/libfribidi-0.dll`, so emoji made of several characters draw as one |
| `calendar_events.py` | Signs in to Google Calendar and reads events from a screenshot or text |

The tools and fixed rules sent to Haiku are cached: [caching.md](caching.md). How cards open without a wait: [responsiveness.md](responsiveness.md).

Words Haiku has handled successfully before [skip it next time](voice-and-learning.md), even where a table here says they go to Haiku.

`bar.jsonl` records what you said, what ran and how long it took. It skips explicit Muse handoffs and Discord requests. `"local": true` marks a command heard on this PC instead of by Wispr Flow. It also logs what you click, except what clipboard items say (a card's button, a file, a row picked instead of your words), with `of` naming the request it was on. Requests it couldn't do show what to build next. It, `nicknames.json`, `corrections.json`, `reminders.json`, `shortcuts.json`, `bookmarks.json`, `discord_names.json`, `project_names.json` and `words.txt` stay on this PC.

`cards.jsonl` records how each answer went away, to show which ones stay too long or too short: its kind, where it was, its time limit, how long it was up and hovered, and how it ended (timeout, ×, esc, click away, voice, pinned, button or replaced). It never has what the card said, and skips Discord, Muse and the 1 second confirmations.

## Problems found while building it

- **Focus didn't come back to text boxes in VS Code.** VS Code saw Alt pressed alone and moved to its menu bar. The app now sends a harmless extra key. In a test text box, focus came back 9 out of 9 times with this, and was lost on the first try without it.
- **File search was slow.** Searching full paths took 4-16 seconds. It now searches names only, then looks inside folders that match, which takes about 2-4 seconds.
- **"lab" matched "syllabus".** Search words now have to match the start of a word.
- **Cards were cut off** when an answer arrived while the card was still sliding in.
- **Fast typing lagged.** The rows now update once your typing catches up.
- **"Notepad" opened a second window.** It now switches to the open one.
- **Windows Terminal dropped down and closed the bar.** While Terminal is open it has Win+` too, the shortcut the bar presses to start Wispr Flow. If another app has the shortcut, the bar now lets only keyboard hooks such as Wispr Flow's see it.
- **Glass, focus and motion.** The bar and cards use Win32 layered windows. Windows Magnifier lets the glass follow the background while keeping these windows visible in screenshots. See [UI challenges](ui-challenges.md) for the drawing code, animation timings and performance checks.

## How it was tested

Small scripts ran the real bar and checked it after every change:

- **Real key presses** were sent through Windows, with a dummy window in front. The script then read what was in the bar, which window had focus, and what the dummy window received.
- **Screenshots** were taken of the bar and cards over bright and dark backgrounds, to check the look.
- **Stand-ins** replaced Dash and Google Calendar, so nothing real was changed. The Dash one was built from its API doc.
- **A throwaway VS Code window** was used to reproduce the focus bug, with the fix on and off.
- **Real calls** checked Haiku's choices on 23 sample requests, and file search on this PC's files.

These scripts were temporary and aren't in the repo.

**Not tested:** a full spoken request through Wispr Flow (starting and cancelling it work), adding or ticking off notes in the real Dash (reading works), and clicking the tray menu.
