# Ask Muse from Jarvis

Press **Alt+Space**, type `m` and press **Space** or **Tab**. The **Ask Muse** chip appears. Type your question and press **Enter**. Jarvis sends it to the conversation open in your signed-in Brave tab. You can keep working while the answer comes back.

**Arlo** is the name of Sunny’s Muse. Both names select the same chat. The card and shortcut still say Muse.

| Say or type | What Muse receives before the formatting instruction |
| --- | --- |
| `m when is the next train?` | `when is the next train?` |
| `Ask Arlo when the lab closes` | `when the lab closes` |
| `Muse, summarize our last discussion` | `summarize our last discussion` |
| `When is the next train, Arlo?` | `When is the next train` |
| `What about Friday? Ask Muse.` | `What about Friday?` |

Either name works at the start or end, with or without “ask”. The single letter `m` works only at the start. You can click **Muse** in the shortcuts row. Backspace at the start of a question restores the typed prefix. If you already have a custom `shortcuts.json`, add the Muse entry from [the built-in shortcuts](../shortcuts.py) to get the chip.

## Enable Muse in Brave

Start with a [working Windows installation of Jarvis](../README.md#setup-windows-only). Run the commands below from the repository root.

1. Open `brave://extensions` in the profile you use for Muse. Enable **Developer mode**, choose **Load unpacked** and select [scripts/muse-probe](../scripts/muse-probe/). If **Jarvis Muse test** is already installed from that folder, click its reload arrow instead. The current extension is **Jarvis Muse**.
2. Allow native messaging if Brave asks. Copy the extension’s 32-letter ID from the extensions page.
3. Replace `EXTENSION_ID` with that ID and register the host for your Windows account.

   ```powershell
   .venv\Scripts\python.exe muse.py --install EXTENSION_ID
   ```

4. Reload **Jarvis Muse**. If its badge reads **OFF**, click its toolbar icon to reconnect. The button only connects. It sends no test message.
5. Open one tab at [muse.ai](https://muse.ai/), sign in and select the intended conversation. Clear any unsent text or attachments. Start Jarvis or choose **Restart** from its tray menu after updating the app.
6. From another app, try `m what is 17 plus 25?`. Look for one outgoing message in Muse and a **Muse replied** card containing **42**. Check that you can continue typing in the other app.

The tab can be focused, behind another tab, or on another Windows desktop. If it's hidden, Jarvis wakes it for the request without moving the window, and Brave shows a “Jarvis Muse started debugging this browser” bar while it does. The tab must stay loaded. For long sessions, a selected tab in its own window reduces the chance that Brave unloads it.

## What the card tells you

- **Asking Muse** means Jarvis is waiting. One request runs at a time.
- **Muse replied** means Jarvis extracted an answer. **Copy** copies the answer. The arrow button at the top, or saying "open in browser" or "open in Muse" while the card is listening, selects the original tab and brings its window forward. Verify any email, booking or other external action in the relevant service.
- **Muse needs attention** includes the reason. If a message may already have gone out, open Muse and inspect the chat before trying again.

A click on Send, a message appearing in the chat and a reply from Muse are three different events. A message can appear while Muse still says “Still sending”. Jarvis never retries automatically because a second send could repeat an action.

## Why a browser extension?

The existing Dash API lets Muse call Dash. Jarvis needed a path in the other direction, from Windows into a particular Muse conversation. We found no documented submission API for that conversation during implementation. The extension can use the signed-in page, including the context already in the chat, without Jarvis storing a Muse password.

JavaScript can read the page’s document structure (the DOM), fill the editor and click the page’s Send button. That avoids switching windows, simulating keystrokes or pasting over the clipboard. The trade-off is dependence on Muse’s page layout, button labels and willingness to follow a formatting instruction.

## Follow one request

```text
Alt+Space → bar.py → router.handle → muse.ask
                                        ↕ authenticated Windows named pipe
                              muse.py --host  (started by Brave)
                                        ↕ Native Messaging over stdin/stdout
                              worker.js       (selects the tab)
                                        ↕ chrome.scripting.executeScript
                              chat.js         (reads and writes the Muse page)
```

1. **Choose the destination.** [shortcuts.py](../shortcuts.py) and [suggest.py](../suggest.py) show the chip and preview. [router.handle](../router.py) recognizes an explicit Muse request before ordinary routing. [muse.parse](../muse.py) strips the address. Haiku cannot choose Muse as a fallback. The question skips tool replay, screen and clipboard expansion, and the normal request log. A correction or an already selected tool follows its own route.
2. **Reach the browser.** The extension calls `connectNative("com.jarvis.muse")`. Brave starts a separate Python host and owns its standard streams. The existing tray process reaches that host over an authenticated local named pipe. This lets the tray restart independently. The pipe carries JSON bytes. On the browser side each UTF-8 JSON message starts with a four-byte little-endian length. The host exits when Brave closes the stream.
3. **Choose one tab.** [worker.js](../scripts/muse-probe/worker.js) requires exactly one loaded Muse tab for a new question. Multiple tabs would leave the destination ambiguous. If the page is hidden or frozen, the worker attaches Brave's debugger and turns on focus emulation, so Muse behaves as if you were looking at it. It detaches when the request ends. If the page won't wake, nothing is sent and the card says so. The worker injects a function into that tab. Only an explicit **Open Muse** request selects the tab and focuses the window.
4. **Send once.** [chat.js](../scripts/muse-probe/chat.js) checks the URL, editor, draft, attachment indicators and busy state. It fills a textarea or editable element, dispatches an input event, then looks for a single enabled Send button. It rechecks the text and attachments before clicking. A five-second cutoff to start, and another after filling, prevent a late send if the tab sleeps.
5. **Return the answer.** The script checks rendered page text roughly every half second for up to a minute. The answer travels back through the same connections. [muse.result_card](../muse.py) builds the result and [bar.py](../bar.py) displays it on the UI thread. The request runs on a worker thread so the bar remains usable.

### Why BEGIN and END appear in the chat

The page contains earlier replies, the current question, controls and possibly an answer that is still streaming. Jarvis appends a formatting instruction to the question. A made-up example of the requested reply looks like this.

```text
BEGIN-a7f32b91
42
END-a7f32b91
```

The eight characters come from a random UUID. They are a label, not a hash of the question or a secret. The outgoing instruction itself contains both labels, so the reader looks for a second BEGIN after the first END and extracts the text up to the final END. The card shows just `42`. If Muse omits a marker, the answer may be visible in the chat but unavailable to the card.

Three identifiers solve different problems.

| Identifier | Purpose |
| --- | --- |
| Host request ID | Matches a browser response to the waiting Python request. A late reply cannot fill the next card. |
| Brave tab ID | Sends **Open Muse** (the card's arrow button) back to the original tab. Changing chats in that tab may hide the original answer. |
| Eight-character tag | Locates the answer inside the page and supports a later read without sending again. |

The question limit is 8,000 characters. The reader accepts a nonempty reply up to 32,000 characters. The page waits 60 seconds after Send, the worker waits about 65 seconds for the page, the host waits 70 seconds for a matching response, and the tray waits 75 seconds for the host. These staggered limits give the inner layer time to report a failure.

## What stays local

The [extension manifest](../scripts/muse-probe/manifest.json) grants scripting access on every site (questions only go to `https://muse.ai/*`; the rest is for [video speed](#video-speed) and [telling you when a page is done](#telling-you-when-a-page-is-done)), Native Messaging and the debugger. Brave can't limit the debugger permission to one site. The worker only attaches it to the Muse tab, and for a moment to a page you asked it to watch, if that page stops drawing while it's hidden. The host registration allows the installed extension ID. The named pipe uses a per-user key and needs no listening web server.

The bridge sends question text and the formatting instruction. It attaches no screenshot or clipboard contents. Jarvis excludes the handoff from normal request history, so **again** skips it. Card button clicks can still be logged. Muse keeps its own conversation, including the markers. Treat anything you type as information you are sharing with Muse.

## Video speed

The same extension reads and sets the speed of what is playing in Brave, for the [media card](bar.md#what-is-playing). `muse.video_speed` sends the title Windows gives for it. The worker looks for tabs with that title, then in tabs that are active or making sound, for a page that names it as playing. In that tab it picks the main video or sound, including ones in embedded frames, and sets the speed on it. It leaves other tabs as they are.

This is why the extension has access to every site. The script only looks at the page's title, what it says it is playing, and its video and audio elements. An extension loaded before this was added needs a reload.

## Telling you when a page is done

For [“tell me when this is done”](bar.md#waiting-for-something), `watch.py` asks the extension about one tab every 2 seconds. [watch.js](../scripts/muse-probe/watch.js) answers whether the page has a Stop button, how much text it has, and what the part you dragged a box around says. It never clicks or changes anything on the page.

- “Tell me when Claude is done” looks at every open tab of that chat site to find the busy one.
- Some pages stop drawing while they're hidden, so their Stop button never goes away. The worker then lets the page draw for about a second, and Brave shows the debugging bar meanwhile.
- Brave doesn't unload a tab to save memory while it's being watched.
- One request goes over the connection at a time, so a watch waits while Muse is answering.

This came with version 1.3 of the extension. After updating, reload it once at `brave://extensions`. See [how waiting works](waiting.md).

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| **OFF** or connection error | Click the extension. If it stays offline, compare its ID to the registered origin, rerun the install command and reload the extension. |
| No tab, multiple tabs or sleeping tab | Leave one signed-in Muse tab in the extension’s profile. Open it and let it finish loading. |
| Chat or editor unavailable | Check the login, open a conversation and clear any draft or attachments. If the UI changed, inspect the editor and button checks in `chat.js`. |
| Muse is asleep in the background | Nothing was sent. Press the card's **Open Muse** button and ask again. Close DevTools on that tab if it's open, since it can block the wake-up. |
| “The Brave extension is an older one” | Click the reload arrow of **Jarvis Muse** at `brave://extensions`, then ask again. |
| “Still sending” or no reply | Open Muse and inspect the chat. A missing marker or changed conversation can prevent extraction. |
| A test prompt remains in the editor | Check whether it also appears in the chat before clearing it. A failed send can leave a draft. |

### Registration and removal

`muse.py --install` writes `host.cmd`, `host.json` and the private `pipe.key` under `%LOCALAPPDATA%\Jarvis\Muse`. The default value of `HKCU\Software\Google\Chrome\NativeMessagingHosts\com.jarvis.muse` points to the host manifest. Keep the key private.

The extension folder retains its original `muse-probe` name to keep the unpacked ID stable. Re-register after moving the repository, replacing the Python environment or changing the ID. Reload the extension after host or JavaScript edits. Restart the tray for changes to the Python client. A change to both roles in `muse.py` requires both steps.

To remove the bridge, remove **Jarvis Muse** in Brave, then remove only the registration key and generated Muse folder listed above. The other Jarvis routes work independently.

## What we verified

- In the first live probe, a hidden tab became visible before the reply could be confirmed. An early focus check stopped observation at exactly that moment. We removed that restriction after testing selected, focused and inactive tabs.
- In one live run, Muse displayed “Still sending” past the timeout. The reply appeared after Brave came forward. **Check reply** recovered the original answer without sending again. A later request stalled the same way until the Muse window was opened, and the card said “Connection lost” after 70 seconds.
- In isolated Chromium, a fake chat that waits until it's visible to deliver stalled in the same way. With the wake-up step it replied in 1 to 3 seconds from hidden and frozen tabs, and the browser never took focus. A page that couldn't be woken received nothing. Sunny then confirmed it on the real Muse page.
- A live question returned in 3.1 seconds with Muse on Desktop 1 while Windows stayed on Desktop 3. Sunny also confirmed replies from an inactive tab on another desktop. These are individual observations, not latency guarantees.
- Isolated Chromium tests used a simulated chat to exercise draft protection, sign-in failure, missing or duplicate tabs, busy state, focused and hidden pages, and late replies. Separate bar checks covered aliases, shortcut selection and Backspace.

## What carries over

The bar, authenticated pipe, browser messaging, request matching and reply cards could serve another integration. The editor checks, reply markers and permission for muse.ai are specific to Muse. A new site needs its own supported access method, permissions and way to tell when the task succeeded. See [parked browser ideas](../BACKLOG.md#muse-and-the-browser).
