# Filling in a question for Claude, Codex or Antigravity

What we learned on December 22, 2026 while testing how the bar could ask an agent in VS Code. The working experiment is [try_ask_agent.py](../scripts/try_ask_agent.py). It fills in the question and never sends it. For the wider design, see [ARCHITECTURE.md](../ARCHITECTURE.md).

## Approach

Windows UI Automation finds buttons and text boxes by name. Screen size, scaling and sidebar position don't matter, so there is no need for mouse positions, icon matching, a vision model or our own VS Code extension.

| Agent | How it works | Box to look for | Time |
| --- | --- | --- | --- |
| Claude | Open `vscode://anthropic.claude-code/open?prompt=<encoded text>`, which starts a new chat tab | Edit, "Message input" | 3-8 s |
| Codex | Press "Open Codex Sidebar" if needed, then set the text directly. Needs no focus | Edit, class `ProseMirror` | About 1 s |
| Antigravity | Select its icon if needed, focus the box, type the text | ComboBox, "Message input" | About 2 s |

Claude is slower because each link loads a new chat page. Its box is writable, so filling in a tab that is already open should be faster, but that is untested.

Tested with Claude Code 2.1.355, Codex 26.1218 and Antigravity 1.14.0. These names come from the extensions and could change in an update.

## Things that caught us out

- **Virtual desktops:** UI Automation's window list leaves out other desktops, so use `EnumWindows`. Focusing a window on another desktop doesn't switch to it, so switch first with `pyvda`.
- **Antigravity ignores set text.** The call succeeds but the box stays empty. It needs real typed characters.
- **A typed newline could send the message.** The script turns newlines into spaces.
- **Taking focus while someone is typing is risky.** Their next Enter can send the filled-in question. Only take focus right after they submit in the bar.
- **Several Claude tabs:** each can have a box called "Message input", so look for the one that holds the question.
- **Walking every control takes seconds.** `FindAll` by control type takes under half a second.
- **Elements vanish while a page loads.** Catch `COMError` and try again.
- **Dialogs can block Claude:** VS Code asks once whether to allow the link, and Claude asks whether to trust a new folder.
- **Codex's button** only appeared in our test window once a file was open.

## Tested

- All three fill in correctly. Codex refused to overwrite a draft; Antigravity has the same check.
- Claude with VS Code minimized.
- Claude and Codex with VS Code on another desktop.

## Not confirmed

- Claude in a real project with several chat tabs open. The last runs could not confirm the text while a folder trust dialog was in the way.
- Whether each agent can open a screenshot from its file path.
- VS Code fully closed.
- Long questions.
