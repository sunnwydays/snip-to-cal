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
| Watch for changes | “Tell me when my grade is posted” or “when this drops below $100” | Track one value, handle sign-outs and notify only when it changes. Respect site polling limits. |
| Learn a repeated task | “When’s my next GO train?” | Try recording the station choices and result on one site. Evaluate Playwright and Claude for learning the steps. Replay stable steps directly. Muse currently returns the answer without the steps. |

Before expanding browser automation, identify which sites need access and what each can read or change. Prefer the smallest useful permission. Keep purchases, submissions and other consequential actions under explicit user control.

## Voice and desktop

- **Local speech.** Hold a key to talk without opening the bar. Compare a small Whisper model with Parakeet on the laptop’s i7-1260P, 16 GB of RAM and no NVIDIA GPU.
- **“Hey Jarvis.”** After local speech works, try openWakeWord locally. Measure battery use before deciding whether to run only on AC power. The earlier 5–10% estimate was a guess.
- **Spoken replies.** Try one sentence with the result first.
- **Mouse and keyboard control.** Evaluate OpenAI Skydive before building a controller.

## Mail

Check unread mail on request or answer “When did my professor say the report is due?” Start with read-only access and links to the original messages. Decide what mail content can go to a model before adding summaries. This would be a direct Jarvis integration, separate from asking Arlo to use services connected to Muse.
