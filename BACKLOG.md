# Parked ideas

These are possibilities, in no particular order. Keep decisions about the running app in [Architecture](ARCHITECTURE.md). When an idea becomes active, give it a plan in the local `plans/` folder. Once it ships, move the useful details into the feature docs and remove the entry here.

## Muse and the browser

The [Muse bridge](docs/muse.md) already carries a question from Windows to a signed-in tab and returns a reply. Its site permission covers only `https://muse.ai/*`. Each idea below needs separate work.

| Idea | What it could look like | First thing to prove |
| --- | --- | --- |
| Give Arlo context | “Arlo, explain this graph” or “Summarize this page” | Let the user choose the relevant screenshot, selection or page text. Show what would leave the PC before sending. |
| Continue a conversation | “What about the train after that?” | Tie a follow-up to the original conversation, even if the tab has since navigated elsewhere. |
| Act on a reply | Save a deadline to Dash or add an event from the card | Preview the item and run the existing local action once on click. Treat reply text as data. |
| Clean up the chat | Remove the visible BEGIN and END markers | Identify the new answer and detect when streaming finishes, including repeated questions and slow replies. |
| Named chats | “Open my ECE345 chat” | Start with a saved URL and nickname. Check provider support before automating a send. For Claude, distinguish a saved web conversation from an API conversation and the existing VS Code draft. |
| Choose an assistant | Send a question to a chosen service or compare two replies | Show each destination before sharing text. Keep a separate request ID and result for each service. |
| Smarter tab management | Find a tab by content, close duplicates or save a course workspace | Start with URLs and titles. Reading page contents needs more access. Preview the tabs before closing any. |
| Course updates | List Quercus deadlines, find lecture slides or summarize Piazza changes | Check available APIs and site permissions. Start with one course and link each result to its source. |
| Watch for Done and changes | ?Tell me when this is done? or ?when my grade is posted? | Parked after missed completions and false alarms. [Saved implementation, tests and restart notes](docs/waiting.md). |
| [Learn a repeated task](#teach-summon-by-demonstration) | “Find this week’s assignments” or “Download past exams for this course” | Teach the task on two courses, then try a third without writing new code. |

Before expanding browser automation, identify which sites need access and what each can read or change. Prefer the smallest useful permission. Keep purchases, submissions and other consequential actions under explicit user control.

## More from the browser

Course downloads, due dates, forms and GO trains have their own plan. These are the ideas left over from trying things out on December 24, 2026.

| Idea | What it could look like | First thing to prove |
| --- | --- | --- |
| What did I miss? | “What did I miss?” lists new announcements and grades across courses | Read them without marking them as read. Say which courses couldn’t be checked. |
| Open one course file | “Open the ECE311 lab 3 handout” | Find it in the saved course folder first, then on Quercus. Ask if two files fit. |
| Keep old courses | “Save my ECE212 stuff” before access goes away | One old course still opened. Check how many others do. |
| Save a job | “Save this job” adds the open posting to the job tracker | Pull the company, role, deadline and link from a few different job sites. Preview before saving. |
| Add an event from a page | “Add this event to my calendar” on an event page | Use the page text instead of a screenshot. Check that dates below the visible part are found. |
| Compare prices | “Find a USB-C cable under $15” shows a few options with links | Get the right price and size from one store. Never add to a cart or buy. |
| Check transit alerts | “Is Line 1 running?” | Read the TTC alerts page. Tell “no alerts” apart from “the page didn’t load”. |

**What each approach is good for**

- **Brave extension.** Best for signed-in sites. On a fake course site it used the login, read every page of a long list and downloaded without opening a tab. It hasn’t been tried on real Quercus yet.
- **Windows accessibility.** Read an open page in about a second with no setup. It silently misses rows that are off screen in long lists, so use it for a quick look and never for “get everything”.
- **Playwright.** Read public shopping, video and transit pages in 3 to 5 seconds. It has none of the user’s logins.
- **Remote control of the browser.** Chrome [can allow it](https://developer.chrome.com/blog/chrome-devtools-mcp-debug-your-browser-session), but asks each session and exposes the whole profile. Too much access for daily use.

Quercus has a data feed, so course tasks don’t need to be taught. Try teaching by demonstration on a site without one.

## Learning and quick answers

Left over from a brainstorm on December 26, 2026.

| Idea | What it could look like | First thing to prove |
| --- | --- | --- |
| Name a routine | Do a few things and say “call that lock in”. Later, “lock in” does them all | Saved corrections can already hold several actions. Decide what happens when one step fails. It would cover saved layouts too. |
| Catch what was just said | “What did they just say?” shows the last two minutes of a lecture or call as text | Keep the sound in memory only, and only while it’s turned on. Time a local Whisper model on the desktop’s GTX 1070. |
| Follow up on a request | “What about Friday?” after a schedule card | Each request goes to Haiku alone today. Decide how long the last one still counts. |
| Find a page you had open | “That soldering page from last week” | Search Brave’s history file on this PC by title. Nothing has to go to Haiku. |
| Copy as LaTeX, a table or code | Snip an equation and paste it as LaTeX | The snip would go to Haiku, unlike Copy text. Compare a few equations with the originals. |
| QR code card | “QR this link” shows a code to scan with a phone | Needs a small library. Check that a phone can scan it off a dark card. |
| Answer Claude from a card | When Claude asks you to pick an option, the choices show on a card and one click answers | Parked because it’s a lot of work for one tool, and Codex and Antigravity would need their own way. For Claude, a `PreToolUse` hook on `AskUserQuestion` can give the answer. A test outside VS Code waited 12 seconds and took it. |

## From a phone

Talked through on December 26, 2026, and parked before any code. The design, the reasons and what to watch for are in `plans/13-text-from-phone.md`.

| Idea | What it could look like | First thing to prove |
| --- | --- | --- |
| Text Summon | Text a Telegram bot to start a code fix ([small fixes](docs/small-fixes.md) was removed), get a file or add a note while away from the PC | A need that comes up often. The likely one is making code changes while out, so check whether Claude Code’s own phone access already covers it. |
| Phone screenshot to calendar | Save a screenshot to a synced Google Drive folder and the event gets added, with Undo on a card | That the folder gets used. This doesn’t need the Telegram bot. |

## Teach Summon by demonstration

The goal is to teach Summon a new skill by doing the task yourself. Start in the browser. Keep webpage monitoring parked until there’s a specific need. A workflow runs when you ask for it.

1. **Watch a demonstration.** Say “Record a workflow called find assignments.” Record the relevant page, controls, choices and expected result while recording is on. Use labels and links so moving a button doesn’t break the task. Skip passwords, sign-in codes and unrelated tabs.
2. **Compare runs.** Demonstrate the same task for another course. Keep the common steps, identify inputs such as course and date range, and flag differences that might be optional. Let the user review the proposed recipe before saving it.
3. **Replay and verify.** Use ordinary code for predictable steps. Wait for the right page, check the course and verify the result. Distinguish “nothing due” from “the page failed to load.” A routine run should need no model calls.
4. **Use judgment where needed.** A known decision can be part of every run, such as choosing which of several vaguely named PDFs contains exam questions. Give AI just that decision and the relevant evidence. Continue with ordinary code once the choice is clear.
5. **Recover from surprises.** If a site changes, pause at the failed step. AI could suggest a replacement control or the user could demonstrate that step again. Verify the fix before saving it. Resume from the last confirmed result to avoid repeating completed actions.

### Workflows worth trying

- **Find assignments.** On Quercus, collect course, assignment, due date and source link for the requested week. Show a single card with any courses that couldn’t be checked. Later, compare with Dash and preview missing tasks or calendar events before adding them.
- **Download course files.** “Download the last three years of practice exams and solutions for ECE345.” Use materials the account can access and download. Match course, term and document type, flag ambiguous files, save into course folders and verify each download. Skip duplicates on the next run. The same pattern could collect lecture slides and lab handouts.
- **Check the next GO train.** Learn the station choices and where the departure appears. Change the destination on a later run. This is a useful second site because it tests a different page structure.

### Explore Playwright and Stagehand

Start read-only on a synthetic course site. Demonstrate the assignment lookup twice, then try a third course with different labels. Can Summon show the right deadlines and source links, distinguish an empty week from a failed page and ask for help only at an ambiguous step?

- **Playwright** can [record interactions as code](https://playwright.dev/docs/codegen). Turn a recording into a repeatable check with course and week as inputs. Use stable labels and explicit assertions. Comparing demonstrations and learning the variables are separate problems.
- **Stagehand** can [suggest an action or extract structured information](https://docs.stagehand.dev/v3/first-steps/quickstart). Try one decision, such as distinguishing a past exam from its answer key. Verify the course, year and document type. Ask if the evidence is inconclusive.
- **Replay and cost.** Compare plain Playwright with a first Stagehand run and a [cached action](https://docs.stagehand.dev/v3/best-practices/caching). Measure model calls and elapsed time. A saved action can point to a different document after a page changes, so check the result each time.
- **Integration decision.** Compare both approaches with the working Brave extension. It reaches an existing signed-in tab on another desktop. A fresh Playwright profile is useful for testing but does not inherit that session. Keep the current Muse route independent while exploring.

**Access.** A signed-in session supplies the user’s existing access. The extension still needs [site permission](https://developer.chrome.com/docs/extensions/develop/concepts/declare-permissions) for each origin it operates on. Ask for access as sites are added. Use the [downloads API](https://developer.chrome.com/docs/extensions/reference/api/downloads) with its permission if Summon needs to track completion. Hand sign-ins and verification prompts back to the user.

## Voice and desktop

- **Local speech.** Hold a key to talk without opening the bar. Compare a small Whisper model with Parakeet on the laptop’s i7-1260P, 16 GB of RAM and no NVIDIA GPU.
- **“Hey Summon.”** After local speech works, try openWakeWord locally. Measure battery use before deciding whether to run only on AC power. The earlier 5–10% estimate was a guess.
- **Spoken replies.** Try one sentence with the result first.
- **Mouse and keyboard control.** Circling what to click is built. Having Summon make the clicks is planned and parked in `plans/12-get-me-there.md` (Parts 2 and 3). Evaluate OpenAI Skydive before building it.

## Windows

From a look at what Windows allows, on 2026-12-24. Brightness, app volumes, media controls, PC stats and clipboard history came out of the same list and are built.

| Idea | What it could look like | What is known, and what to prove first |
| --- | --- | --- |
| Saved layouts | “Save this as study mode”, then “study mode” | Opens the apps, places the windows, and sets the sound and Night light. Mostly combines existing tools. Parked because window moving isn't used much yet. |
| Search inside files | “Find the PDF that mentions Nyquist” | Windows keeps its own index of what files say, and a test query from a script returned results. It only covers the folders it indexes, so check that course folders are included. |
| Recent downloads | “Open my latest download”, “move it to ECE345” | Ordinary file work. Moving needs Undo and a check for a file of the same name. |
| Reminders tied to an app | “Remind me when I next open Discord” | Windows can report when the front window changes. Decide what happens if the app is already open. |
| Quick settings | “Dark mode off”, “Bluetooth off”, “Wi-Fi off” | The current states can be read. Changing them is untested. Turning Wi-Fi off also cuts off Haiku. |
| Power | “Shut down in 30 minutes”, “stay awake for an hour” | Shutting down needs a countdown card with Cancel. |
| Empty the recycle bin | “Empty the recycle bin” | Its size can be read. Emptying can't be undone, so show the size and ask first. |
| Missed notifications | “What did I miss?” | Windows says the app may read notifications, but there were none to read at the time. Prove it with a real one. Keep their text out of the log and away from Haiku. |
| Press a button by name | “Click Submit” | The library used for browser tabs can press buttons in many apps. A wrong press could do damage, so start with a short list of safe ones. |
| Save an OBS clip | “Save that clip” | OBS can be controlled from other programs. Check that its replay buffer is on. |

**Looked at and skipped**

- **Do Not Disturb.** Microsoft restricts starting and stopping [Focus sessions](https://learn.microsoft.com/en-us/windows/apps/windows-app-sdk/applifecycle/focus-session), and the registry workarounds are undocumented.
- **Connecting a particular Bluetooth headset.** Only [driver-level documentation](https://learn.microsoft.com/en-ca/windows-hardware/drivers/audio/ksproperty-oneshot-reconnect) turned up. Switching to one that is already connected works today.
- **Windows' built-in AI features.** Many need an NPU, and none was found on this laptop.

## Mail

Check unread mail on request or answer “When did my professor say the report is due?” Start with read-only access and links to the original messages. Decide what mail content can go to a model before adding summaries. This would be a direct Summon integration, separate from asking Arlo to use services connected to Muse.
