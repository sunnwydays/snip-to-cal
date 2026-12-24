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

It also remembers what it picked. Once Haiku handles a request and it works, the same words skip Haiku from then on, ignoring capitals, punctuation and spacing. Only the tool and its settings are kept, so it looks again at what's open, playing or on your lists and says what it finds now. Finding nothing later (no Gmail tabs to close) doesn't make it forget.

Some requests always go to Haiku: ones it couldn't do, jokes, facts it answers in words, calendar events, timed reminders, lock and sleep, agent questions, days other than today or tomorrow on your schedule, and anything where it added a year or month you didn't say. Pressing **Undo**, **Reopen** or **Wrong**, saying "undo", or correcting it makes it forget. A first try that fails isn't remembered. It's all rebuilt from `bar.jsonl` at startup (`memory.py`).

You can correct any request by saying it again your way.

1. You say "what's on my plate" and it searches the web.
2. You say "no, I meant my to-dos", or press **Wrong** and reword it.
3. Haiku gets your first words, what it did and your correction, and picks again.
4. The right action runs.
5. It saves the pair to `corrections.json`. The card says so, with Undo.
6. Next time, the same words run straight away. Similar words go to Haiku with that pair as an example.

### Rules

- Only an explicit correction changes behaviour. Closing a card or rephrasing without flagging it is only logged.
- A correction is saved only after the corrected action works.
- If you give up and ask for something unrelated, Haiku treats it as a new request: it runs, and nothing is saved. Esc drops the flag.
- Requests with dates or free text ("dentist tomorrow") are never replayed as saved. They stay examples. "Today" and "tomorrow" replay when the words don't name a particular day.
- Correcting doesn't reverse the wrong action. The card offers Undo where it can, and says what's left to clean up.
- **Wrong** shows on a card only when Haiku picked the action. **Fix**, beside recent requests in the bar, covers the rest and stays available after a card disappears.

### Around it

- **Word list:** course codes and names in `words.txt`, so dictation mistakes like "ece3rm" get fixed.
- **Replay check:** a script runs the saved phrases through Haiku, without doing anything, and lists the ones that now come out differently.
- **Missing tools (by hand for now):** requests nothing can handle are logged, and the frequent ones are built next.
