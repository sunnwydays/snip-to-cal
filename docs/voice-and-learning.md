# Toward a voice assistant that learns from you

The bar accepts speech through Wispr Flow and learns from corrections. See [the bar guide](bar.md) for the full command list.

## Using voice

Press Alt+Space, speak, then tap the hotkey again to submit. You can also type and press Enter. [VS Code agents](ask-agents.md) get a draft for review. [Muse or Arlo](muse.md) receives an explicit request immediately. Ideas for speaking without the bar live in the [voice backlog](../BACKLOG.md#voice-and-desktop).

## Understanding different wordings

There are many ways to ask for the same thing. Claude Haiku works as a labeler: it reads what you said and picks a tool with its details. Obvious requests, such as an exact app name, skip Haiku.

Haiku only picks. It doesn't chat, and a tool does the work.

## How it improves

No model is retrained. The app keeps a list of what you meant, which you can open and edit.

It does this for app names: once it works out that "vscode" means Visual Studio Code, it remembers, and **Wrong app** fixes a bad guess. Requests are logged in `bar.jsonl`.

## It improves itself from the model's picks

Once Haiku handles a request and it works, the same words skip Haiku from then on, ignoring capitals, punctuation and spacing. The more you use it, the less it needs to ask. Only the choice is kept: the tool and its settings. The tool runs again each time, so it looks at what's open, playing or on your lists now. Finding nothing later (no Gmail tabs to close) doesn't make it forget.

### Settings and variables

The settings are saved with the choice, including ones taken from your words, such as a volume level, an app name or a to-do. "This" and "what I copied" are saved as a placeholder, filled with what's on your screen or clipboard at the time.

A saved wording doesn't become a pattern. Remembering "add milk to Buy" does nothing for "add eggs to Buy", which goes to Haiku once and is then remembered too. Wordings with a slot for any value, such as "volume 30", are the set phrases written in the code.

### What isn't saved

Things it couldn't do, jokes, facts it answers in words, calendar events, timed reminders, lock, sleep and hibernate, agent questions, days other than today or tomorrow on your schedule, and anything where it added a year or month you didn't say. A first try that fails isn't saved either.

### Fixing a wrong pick

Press **Undo**, **Reopen**, **Wrong** or **Fix**, say "undo", or say "no, I meant…", and it forgets that wording. Other wordings saved for the same thing need fixing one at a time. It's all rebuilt from `bar.jsonl` at startup (`memory.py`), so there's no extra file to look after.

## Corrections

You can correct any request by saying it again your way.

1. You say "what's on my plate" and it searches the web.
2. You say "no, I meant my to-dos", or press **Wrong** and reword it.
3. Haiku gets your first words, what it did and your correction, and picks again.
4. The right action runs.
5. It saves the pair to `corrections.json`. The card says so, with Undo.
6. Next time, the same words run straight away. Similar words go to Haiku with that pair as an example.

The [research on automatic corrections](automatic-corrections.md) explores when a quick retry could teach Summon without pressing **Wrong**. This is still a proposal.

### Rules

- Closing a card doesn't make it forget anything. Rephrasing without flagging it only counts as [a quick second try](#asking-again).
- A correction is saved only after the corrected action works.
- If you give up and ask for something unrelated, Haiku treats it as a new request: it runs, and nothing is saved. Esc drops the flag.
- Requests with dates or free text ("dentist tomorrow") are never replayed as saved. They stay examples. "Today" and "tomorrow" replay when the words don't name a particular day.
- Correcting doesn't reverse the wrong action. The card offers Undo where it can, and says what's left to clean up.
- **Wrong** shows on a card only when Haiku picked the action. The **flag** icon beside recent requests in the bar covers the rest and stays available after a card disappears.
- **Edit prompt** (pencil icon, right of the flag icon on recent requests in the bar; cards don't have it) retries or tweaks your prompt as a fresh request without saving a correction pair (a typed word fix can still be [remembered](#misheard-words)). Both **Edit prompt** and **Wrong** pre-fill your original words highlighted with Wispr Flow listening: speak to replace and send, or click / press arrows / type to edit first. The latest failed request also appears at the top of Recent as **Failed**, and **Tab** on any Recent row loads it into the bar to edit.

### Asking again

If the first answer was wrong and you just ask again, it can learn from that too (`retries.py`).

1. You say "how much memory is left for installing games?" and it shows RAM.
2. You reopen the bar and say "show my disk space", which is right.
3. Three seconds later Haiku gets both requests and the name of what each one did, never what the cards said. It decides whether the second one fixes what the first one missed.
4. If it's sure, the first words show disk space from then on. A small card says so, with **Undo save**.

- **When it compares:** you reopened the bar within 2 seconds of seeing the result, or within 12 if the first one failed or both name the same thing. It looks at up to the last 4 tries, and only the first wording of the same goal is saved.
- **What it can learn:** cards that only show something (AI usage, Dash lists, PC stats, audio, printer, reminders), and an app you then opened by its exact name or picked. Anything else in between, such as a search, a note or a message, ends the group.
- **What it leaves alone:** set phrases, app nicknames and corrections you made yourself always win. These saves only count for exactly those words, and Haiku doesn't see them as examples.
- Reopening the bar cancels a save that is about to happen. If it's unsure, offline or too slow, nothing is saved. **Undo save** also stops it from learning that pair again, even after a restart (it's read back from `bar.jsonl`).

### Misheard words

Fix a word with **Edit prompt**, and it can be fixed in everything you dictate later (`mishearings.py`).

1. "code X quota" comes out wrong.
2. You press **Edit prompt**, type "Codex" over "code X" and press Enter.
3. The request works, and a small card says it saved the fix, with **Undo**.
4. Next time, "open code X" shows as "open Codex" and runs.

- **What counts:** one typed change of 1 to 3 words that look alike, with at least one other word left as it was. Saying it again, adding or removing words, changing a number, day or everyday word, and replacing a name it already knows (an app, project, AI tool or word in `words.txt`) don't count.
- **When it saves:** at once if the new word is a known name and the old one was several words or had a digit. Anything else, such as "cloud" → "Claude", after the same fix twice.
- **What it changes:** dictated text only, whole words only. Typed text, Muse and Discord requests, and words with their own correction stay as they are.
- **Taking it back:** **Undo** stops it for good. Editing it back ("Codex" → "code X") removes it. The list is `mishearings.json`.

### Around it

- **Word list:** course codes and names in `words.txt`, so dictation mistakes like "ece3rm" get fixed.
- **Replay check:** a script runs the saved phrases through Haiku, without doing anything, and lists the ones that now come out differently.
- **Missing tools (by hand for now):** requests nothing can handle are logged, and the frequent ones are built next.
