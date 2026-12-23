# Toward a voice assistant that learns from you

Written December 22, 2026. Where the app is heading and how it improves. Parts marked **planned** are not built.

## Where this is going

The goal is to say what you want from any window and go back to work, without learning commands or clicking through menus. It started as a tool that turned screenshots into calendar events, and is moving toward the [voice assistant proposal](../plans/done/voice-assistant.md).

**Today:** tap Alt+Space, speak when Windows voice typing is listening, then tap again when your words appear. Or type and press Enter. It opens apps and websites, finds files, searches the web, controls volume and media, uses the clipboard, copies text from the screen and answers questions about it, adds calendar events and reminders, and uses Dash. See [bar.md](bar.md).

**Planned:**

- Asking Claude in VS Code ([plan 2](../plans/done/2-ask-agents.md)) and Muse ([plan 3](../plans/3-muse.md))
- Speaking without the bar ([later list](../ARCHITECTURE.md#later))

## Understanding different wordings

There are many ways to ask for the same thing. Claude Haiku works as a labeler: it reads what you said and picks a tool with its details. Obvious requests, such as an exact app name, skip Haiku.

Haiku only picks. It doesn't chat, and a tool does the work.

## How it improves

No model is retrained. The app keeps a list of what you meant, which you can open and edit.

It does this for app names: once it works out that "vscode" means Visual Studio Code, it remembers, and **Wrong app** fixes a bad guess. Requests are logged in `bar.jsonl`.

For volume up and down, the router checks the last 500 requests for the same wording, ignoring case. If the latest match ran just that one volume action successfully, the repeat can skip Haiku. A correction takes priority. A failed attempt, a correction to that wording or a request with several actions stops this shortcut. It doesn't create a new entry in `corrections.json` or teach the app other controls such as lock or sleep.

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
