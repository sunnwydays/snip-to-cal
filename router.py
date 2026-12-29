"""Decides what a request means. Questions for agents, saved corrections, set phrases for help, windows, tabs, volume,
Night light, timers and undo, bookmarks, Google Maps, what to click, app names, nicknames, system controls, web addresses, searches of the web or one site,
"google this" and "copy text" go directly, everything else through Haiku."""
import datetime as dt
import itertools
import json
import queue
import re
import threading
import time
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

import actions
import agents
import ai_usage
import bookmarks
import calendar_events
import connectors
import corrections
import discord_chats
import fixes
import maps
import media
import memory
import muse
import pcstats
import pointing
import printer
import repos
import shortcuts
import watch
import windows
from actions import Result
from calendar_events import MODEL, TZ

ROOT = Path(__file__).resolve().parent
CAPTURES = ROOT / "captures"     # screenshots given to agents
LOG = ROOT / "bar.jsonl"    # every request and where it went
CARDS = ROOT / "cards.jsonl"    # how long each answer was up and how it went away
_client = _http = None
_client_lock = threading.Lock()
_log_lock = threading.Lock()    # requests finish on their own threads, and two writes at once overwrite each other
KEEP_OPEN_S = 60        # an idle connection to Anthropic is kept this long. Longer risks a dead one after a Wi-Fi change

SECOND_TRY_S = 4        # Haiku usually answers in 1 to 3 s. After this long it is asked again, beside the first


def _load_history():
    """Every row in the log. A broken line is skipped, so it can't take the rest of the history with it."""
    try:
        lines = LOG.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


_logged = _load_history()
history = _logged[-500:]    # recent requests, newest last


def _tool(name, description, /, strict=True, **props):
    """The API takes about 20 strict tools, so the ones whose function copes with a missing input aren't."""
    return {"name": name, "description": description, "strict": strict,
            "input_schema": {"type": "object", "properties": props, "required": list(props),
                             "additionalProperties": False}}


STR = {"type": "string"}
OPT = {"type": ["string", "null"]}
WORDS = {"type": "array", "items": STR}
DESKTOPS = [*"123456789", "next", "previous"]

TOOLS = [
    _tool("open_app", "Open an installed app, or switch to it if it is already open. A code project is open_project.",
          name={**STR, "description": "Exactly as written in the app list. If it isn't in the list, the name the user said"},
          new_window={"type": "boolean", "description": "true only if they ask for a new or another window"},
          window={**OPT, "description": "Only if they name one window of the app, e.g. its project or document: "
                                        "just that name. Else null"}),
    _tool("close_app", "Close an app's window, or all its windows. Never open_app for this.",
          name={**OPT, "description": "Exactly as written in the app list, else the words they used for the window. "
                                      "null for 'this window'"},
          all_windows={"type": "boolean", "description": "true only if they say all, every or both, or 'windows'"},
          window={**OPT, "description": "Only if they name one window of the app: just that name. Else null"}),
    _tool("find_files", "Find files or folders on this PC by name. Not by their contents.",
          any_of={**WORDS, "description": "The one distinctive term, plus other spellings of it. The file's name or a "
                                          "folder it is in must contain one of these. e.g. ['ece345', 'ece 345']"},
          also={**WORDS, "description": "Other words likely in the name, with synonyms, best first. e.g. ['lab', 'report']"},
          extensions={**WORDS, "description": "Only if the kind of file is clear, e.g. ['pdf', 'docx'] for a report. Else []"},
          folders_only={"type": "boolean"}),
    _tool("open_url", "Open a website in the browser. Only when no installed app or bookmark is what they named.",
          url={**STR, "description": "An http or https address, e.g. 'https://www.youtube.com'"}),
    _tool("open_bookmark", "Open one of their bookmarks, a website they open by name.", strict=False,
          name={**STR, "description": "Exact name from their bookmarks"}),
    _tool("open_maps", "Open Google Maps with directions or the travel time to a real place, or at a place when they say "
                       "map or maps. It can't take a time to leave or arrive: leave that out. Not for getting to a "
                       "setting, page or level, and not for fares.", strict=False,
          place={**STR, "description": "Where to, or what to find, in their words"},
          directions={"type": "boolean", "description": "false only to look a place up on the map"},
          origin={**OPT, "description": "Where from, or null for where they are"},
          mode={**OPT, "description": "driving, transit, walking or bicycling, only if they named one. Otherwise null: never pick one for them"}),
    _tool("save_bookmark", "Save a website as a bookmark. Only when they say bookmark, or to save a link under a name.",
          strict=False,
          name={**STR, "description": "What they want to call it"},
          url={**STR, "description": "The address they said, or {clipboard}"}),
    _tool("control_pc", "Volume, media playback, locking, sleeping or hibernating this PC. Not shutting down or restarting, and "
                        "not an exact volume level, one app's volume or brightness.",
          action={"type": "string", "enum": actions.SYSTEM_ACTIONS}),
    _tool("copy_text", "Read the text in a part of the screen, which the user then drags around, and copy it. For "
                       "'copy the text from that picture' or 'grab these words'. Not for text already copied."),
    _tool("ask_screen", "Answer about what is on screen: explain an error, diagram or anything shown, summarize, "
                        "translate, proofread, check an answer, or draft a reply to a message shown (drafted only, "
                        "never sent). A bare 'this' means the screen here. Not for copied text."),
    _tool("show_me", "Circle what to click in the window in front of them, for where a button, menu or setting is, or how "
                     "to do something in the app or page they are using. If they name another app or site, search_web. "
                     "Never for a real place, a file or an open window, and not to explain what something shown is, "
                     "means, does or is for: that is ask_screen.", strict=False,
          goal={**STR, "description": "Their question, in their exact words"}),
    _tool("remind", "Remind the user at a time. Only if they give a time or a delay.",
          text={**STR, "description": "Just what to remind them of, e.g. 'stretch'"},
          in_minutes={**STR, "description": "For 'in ...': the delay in minutes, e.g. '20' or '120'. Else ''"},
          date={**STR, "description": "YYYY-MM-DD, '' for today or with in_minutes"},
          time={**STR, "description": "HH:MM 24h, '' with in_minutes. A bare hour from 1 to 7 is pm"}),
    _tool("list_reminders", "Show the reminders still to pop up, to check or cancel them."),
    _tool("search_web", "Search the web in the browser, for questions about the world: facts, news, weather, prices.",
          query={**STR, "description": "What they want searched, in their exact words"}),
    _tool("tell_joke", "Tell the user a joke.",
          joke={**STR, "description": "A short, clean joke, about their topic if they name one"}),
    _tool("move_windows", "Put windows on a side or corner of the screen, or minimize, maximize or restore them, or "
                          "send them to a virtual desktop or bring them here.",
          strict=False,
          moves={"type": "array", "items": {"type": "object", "required": ["name", "window", "place", "screen"], "properties": {
              "name": {**OPT, "description": "The app as written in the app list, else the words they used for the "
                                             "window. null for 'this' or 'it'"},
              "window": {**OPT, "description": "Only if they name one window of an app, else null"},
              "place": {"type": ["string", "null"], "enum": [*windows.PLACES, "maximize", "minimize", "restore", None],
                        "description": "The side or corner of a screen. null if they only say which screen"},
              "screen": {"type": ["string", "null"], "enum": [*windows.SCREENS, None],
                         "description": "Only if they say which screen or monitor, else null. Said once for several "
                                        "windows, give it to each. 'other' for 'the other screen'"},
              "desktop": {"type": ["string", "null"], "enum": [*DESKTOPS, "other", "here", None],
                          "description": "Only for a virtual desktop: its number, 'next', 'previous', 'other', or "
                                         "'here' for 'bring it here'. Else null"}}}}),
    _tool("pin_window", "Keep a window on top of the others, e.g. a video or notes, or stop doing that.",
          strict=False,
          on={"type": "boolean", "description": "false to unpin"},
          name={**OPT, "description": "The app as written in the app list, else the words they used for the window. "
                                      "null for 'this' or 'it'"}),
    _tool("go_back", "Switch to the window they were in before this one.", strict=False),
    _tool("list_windows", "Show which windows are open.", strict=False,
          app={**OPT, "description": "The app as written in the app list, or null for every window"},
          desktop={"type": ["string", "null"], "enum": [*DESKTOPS, "other", None],
                   "description": "Only if they ask about a virtual desktop: its number, or 'other'. Else null"}),
    _tool("switch_desktop", "Switch to another virtual desktop.", strict=False,
          to={"type": "string", "enum": DESKTOPS, "description": "Its number from the left, or 'next' or 'previous'"}),
    _tool("close_tabs", "Close browser or editor tabs. Never close_app for tabs.", strict=False,
          which={"type": "string", "enum": ["current", "matching", "all"],
                 "description": "'current' for this tab, 'matching' for tabs named by site or subject, 'all' for "
                                "every tab of this window"},
          match={**OPT, "description": "For matching: the site or a word from the title, e.g. 'youtube'"},
          every={"type": "boolean", "description": "true if they say all, every or 'tabs'"}),
    _tool("set_volume", "Set the volume to a level.", strict=False,
          level={"type": "integer", "description": "0 to 100"}),
    _tool("audio_info", "Show the audio output or microphone in use, its volume or mute state, or those connected.",
          strict=False,
          device={"type": "string", "enum": ["output", "mic"]},
          show={"type": "string", "enum": ["device", "volume", "list"],
                "description": "'volume' also for whether it is muted"}),
    _tool("set_audio_device", "Switch the audio output (speakers, headphones) or the microphone.", strict=False,
          device={"type": "string", "enum": ["output", "mic"]},
          name={**STR, "description": "The device in their words, e.g. 'headphones' or 'webcam'"}),
    _tool("set_mic", "Set the microphone's volume, or mute or unmute it.", strict=False,
          level={"type": ["integer", "null"], "description": "0 to 100, else null"},
          muted={"type": ["boolean", "null"], "description": "true to mute, false to unmute, else null"}),
    _tool("set_night_light", "Turn Windows Night light (the warm screen colour) on or off, toggle it, or set how strong it is.",
          strict=False,
          on={"type": ["boolean", "null"], "description": "true for on, false for off, null to toggle it"},
          strength={"type": ["integer", "null"], "description": "0 to 100, only if they say how strong. Else null"}),
    _tool("app_volume", "Set or mute the volume of one app, leaving the rest, or show the volume of each app and which "
                        "are making sound.", strict=False,
          app={**OPT, "description": "The app, or null to show them all. A site such as YouTube is fine"},
          level={"type": ["integer", "null"], "description": "0 to 100, else null"},
          change={"type": ["integer", "null"], "description": "How much louder (20) or quieter (-20), else null"},
          muted={"type": ["boolean", "null"], "description": "true to mute, false to unmute, else null"}),
    _tool("set_brightness", "Set the brightness of the screens or one of them, or show it (level and change null).",
          strict=False,
          level={"type": ["integer", "null"], "description": "0 to 100, else null"},
          change={"type": ["integer", "null"], "description": "How much brighter (20) or dimmer (-20), else null"},
          screen={"type": ["string", "null"], "enum": [*actions.SCREENS, None],
                  "description": "Only if they name one, else null for all"}),
    _tool("pc_info", "Show how busy this PC is (CPU, GPU, RAM), which apps take the most, its battery, free storage or specs.",
          strict=False,
          show={"type": "string", "enum": actions.PC_INFO,
                "description": "'usage' for how busy it is, 'memory', 'cpu' or 'gpu' for which apps take the most of it"}),
    _tool("show_clipboard", "Show the last things the user copied, to copy one again.", strict=False),
    _tool("control_media", "Show what is playing, or control it: one app's playback, skipping within it, its "
                           "speed, or going to its window. Speed is never volume. Plain "
                           "pause, next and previous are control_pc.", strict=False,
          action={"type": "string", "enum": ["info", *media.ACTIONS, "skip", "go_to", "speed", "faster", "slower", "show"],
                  "description": "'skip' moves by seconds, 'go_to' goes to a time in it, 'speed' sets how fast it "
                                 "plays, 'show' switches to its window or tab"},
          app={**OPT, "description": "The app or site, only if they name one, e.g. 'YouTube Music', which is not "
                                         "'YouTube'. To play or pause one thing of several, words from its title "
                                         "also work, or 'music' or 'video'. Else null"},
          seconds={"type": ["number", "null"], "description": "For skip, below 0 to go back. For go_to, the time. "
                                                                   "For speed, the speed: 1 is normal"}),
    _tool("answer", "Answer on a card: arithmetic, unit conversions, and short facts that don't change over time. "
                    "Anything current or local is search_web.", strict=False,
          expression={**STR, "description": "For sums and conversions, a Python expression to work out, e.g. "
                                            "'0.18*64' or '5*1.609344'. Else ''"},
          unit={**STR, "description": "The result's unit, e.g. 'km'. Else ''"},
          answer={**STR, "description": "For facts: the answer in a sentence or less. Else ''"}),
    _tool("start_timer", "Start a countdown timer.", strict=False,
          minutes={"type": "number", "description": "e.g. 10, or 0.5 for 30 seconds"},
          label={**STR, "description": "What it is for, if said. Else ''"}),
    _tool("show_help", "Show what this app can do, with examples to try. For 'what are you able to do' or 'how do I "
                       "use this'.", strict=False),
    _tool("undo", "Take back the last thing done, e.g. 'reverse that' or 'reopen it'.", strict=False),
    _tool("again", "Do the last request once more.", strict=False),
    _tool("cant_do", "Anything the other tools don't do: reading, moving or deleting calendar events, sending or "
                     "searching email, controlling other things inside apps, "
                     "shutting down or restarting.",
          needs={"type": "string", "enum": ["calendar", "email", "other"]}),
]

DASH_TOOLS = (
    _tool("add_note", "Add notes or to-dos to Dash. Also for 'remind me to ...' with no time.",
          text={**STR, "description": "Just the item, in the user's words, without the list name. One per line"},
          category={**OPT, "description": "A Dash category. null if unclear"}),
    _tool("read_notes", "Show notes from Dash.",
          category={**OPT, "description": "'Todo' for what they have to do. null only for a search across everything"},
          search={**OPT, "description": "Words every note must contain"},
          open_only={"type": "boolean", "description": "true for to-dos that have no time yet"}),
    _tool("complete_note", "Tick a Dash note off as done. Also to remove, delete or cross an item off a Dash list.",
          search={**STR, "description": "1-2 words certain to be in the note"}, category=OPT),
    _tool("open_dash", "Open Dash in the browser, at one of its lists or the schedule. Only when they say Dash, or ask to "
                      "see one of its lists in the browser.",
          category={**OPT, "description": "A Dash category or 'Schedule'. null for the list just shown"}),
    _tool("read_schedule", "Show the user's planned day.",
          date={**STR, "description": "'today', 'tomorrow' or YYYY-MM-DD"},
          days={"type": "integer", "description": "1 to 7"}),
)
DASH_EXAMPLES = (
    '\n- "add toothpaste to buy" -> add_note text "toothpaste", category "Buy"'
    '\n- "I need to email Sam tomorrow" or "I need to return the form" -> add_note (still to do, not a request to send email)'
    '\n- "add this to Buy" -> add_note text "{clipboard}", category "Buy"'
    '\n- "add the item on screen to Buy" -> add_note text "{screen}", category "Buy"'
    '\n- "I called the dentist" or "I returned the form" (already done) -> complete_note search "dentist" or "form"'
    '\n- "remove milk from the bring list" or "cross milk off" -> complete_note search "milk"'
    '\n- "let me see my buy list on Dash" -> open_dash category "Buy"'
    '\n- "remind me to email Alex" or "remind me tomorrow to email Alex" (no time) -> add_note'
)

CALENDAR_TOOLS = (
    _tool("add_event", "Put an event on the user's calendar.",
          source={"type": "string", "enum": ["words", "screen", "clipboard"],
                  "description": "'words' only if the request itself says what and which day. 'screen' if it says "
                                 "no day, even when it names the event: the rest is read from the screen. "
                                 "'clipboard' for what they copied. For screen and clipboard fill in only what "
                                 "they said themselves ('but it starts at 3' -> start '15:00'), else ''"},
          title={**STR, "description": "Short, e.g. 'Dentist'. Else ''"},
          date={**STR, "description": "YYYY-MM-DD, else ''"},
          start={**STR, "description": "HH:MM 24h, '' if all day. A bare hour from 1 to 7 is pm"},
          end={**STR, "description": "HH:MM 24h, '' if not said"},
          location={**STR, "description": "Only if said, else ''"},
          unsure={**STR, "description": "Max 12 words, only if something was misheard or could mean two days. "
                                        "Else ''"},
          choices={"type": "array",
                   "description": "With unsure, if it could be one of 2 or 3 things: each of them in full, so the "
                                  "user can pick. Else []",
                   "items": {"type": "object", "additionalProperties": False,
                             "required": ["date", "start", "location"],
                             "properties": {"date": {**STR, "description": "YYYY-MM-DD"},
                                            "start": {**STR, "description": "HH:MM 24h, '' if all day"},
                                            "location": STR}}},
          remind_minutes={**STR, "description": "Only if they say how long before the event to be reminded, in "
                                                "minutes, e.g. '120' for 2 hours before. Else ''"}),
)
CALENDAR_EXAMPLES = (
    '\n- "dentist Tuesday at 3" -> add_event source "words", title "Dentist", that Tuesday\'s date, start "15:00"'
    '\n- "add this to my calendar" or "add just the midterm to my calendar" -> add_event source "screen"'
    '\n- "save the ECE345 midterm" or "save this event" (no day said) -> add_event source "screen"'
    '\n- "save this as study group and remind me 2 hours before" -> only add_event source "screen", remind_minutes "120"'
    '\n- "add what I copied to my calendar" -> add_event source "clipboard"'
)

DISCORD_TOOLS = (
    _tool("send_discord", "Send one Discord message now to a person or chat they name. Never for 'remind me to message' "
                          "someone, for email, or to draft a reply to what is on screen.", strict=False,
          to={**STR, "description": "The person or chat, as they said it"},
          message={**STR, "description": "Only what to send, in their own words, unchanged: \"I'm running late\""}),
    _tool("check_discord", "Show new Discord messages, from one person or chat or from everyone.", strict=False,
          who={**OPT, "description": "The person or chat, as they said it. null for everyone"}),
)
DISCORD_EXAMPLES = (
    '\n- "let Alex know I\'m running late" -> send_discord to "Alex", message "I\'m running late"'
    '\n- "see if Alex wrote back" -> check_discord who "Alex"'
)

AI_USAGE_TOOLS = (
    _tool("ai_usage", "Show remaining 5-hour and 7-day quota for Claude, Codex and Antigravity.", strict=False,
          provider={"type": ["string", "null"], "enum": [*actions.AI_TOOLS, None],
                    "description": "Only if they name one, else null. Gemini is antigravity"}),
)
AI_USAGE_EXAMPLES = (
    '\n- "how\'s my AI usage" or "check my AI quota" -> ai_usage'
    '\n- "what\'s my usage for Claude" or "how much Antigravity do I have left" -> ai_usage, provider claude or antigravity'
    '\n- "check my Codex quota" -> ai_usage, provider codex'
)

VSCODE_TOOLS = (
    _tool("open_project", "Open or switch to one of their code projects (a folder) in VS Code. Also for a VS Code "
                          "window of or in a project. Never find_files or open_app for that.", strict=False,
          name={**STR, "description": "The project, spelled as in the project list if it is there"}),
    _tool("open_terminal", "Open a terminal in one of their projects and type a command, which they check and send "
                           "themselves. Only when they ask for a terminal, or for a command such as an install, a "
                           "script or a commit.", strict=False,
          project={**OPT, "description": "The project, spelled as in the project list if it is there. null if they name none"},
          command={**STR, "description": "One line for Windows PowerShell 5.1 (; not &&), or '' for just the terminal. "
                                         "Keep a commit message in their words. Branch names take hyphens, not "
                                         "spaces: dark-mode"}),
)
VSCODE_EXAMPLES = (
    '\n- "open the summon project", "open my summon in VS Code" or "open a VS Code window in summon" -> open_project name "summon"'
    '\n- "commit summon with message fix the timer" -> open_terminal project "summon", command "git add -A; git commit -m \'fix the timer\'"'
    '\n- "open a terminal in summon and type npm install" -> open_terminal project "summon", command "npm install"'
)

GIT_TOOLS = (
    _tool("run_git", "Git in one of their projects, done right away: pull, push, fetch (what is new on GitHub), status "
                     "(what isn't committed or pushed yet) or log (recent commits). Only these plain commands: any "
                     "other, or one with options, is open_terminal.", strict=False,
          action={"type": "string", "enum": [*repos.ACTIONS]},
          project={**OPT, "description": "The project, spelled as in the project list if it is there. null if they "
                                         "name none"}),
)
GIT_EXAMPLES = (
    '\n- "get the latest for summon" -> run_git action "pull", project "summon"'
    '\n- "git push some in" -> run_git action "push", project "summon" (a misheard name, not part of the command)'
    '\n- "what haven\'t I committed" -> run_git action "status", project null'
)

PRINTER_TOOL = _tool("printer_status", "Show live 3D printer status: state, progress, time left, layer, nozzle and bed "
                                       "temperatures, and errors. Read only.", strict=False)
PRINT_WATCH_TOOL = _tool("watch_print", "Notify when the active 3D print finishes, pauses or fails. "
                                       "Only when the user explicitly names the print or printer.", strict=False)
PRINTER_TOOLS = (PRINTER_TOOL, PRINT_WATCH_TOOL)
PRINTER_EXAMPLES = (
    '\n- "how\'s my print" or "is the 3D printer done" -> printer_status'
    '\n- "tell me when my print is done" -> watch_print'
)
FIXES_TOOLS = (
    _tool("hand_off_fix", "Hand off a small code fix to Claude, Codex or Antigravity in an isolated git worktree copy. "
                          "Also when they want an app, site or project they are building changed without saying fix: 'make it so "
                          "that ...', 'change this'. Not for changing windows, sound, the screen, PC settings or Dash, or "
                          "opening a project. "
                          "When done, the user reviews it. Never for drafting a question to send "
                          "yourself (ask_agent) or running a shell command (open_terminal).", strict=False,
          task={**STR, "description": "What to fix or change, in their words"},
          project={**OPT, "description": "The project, spelled as in the project list if it is there, else as they said it. null only if they name none"},
          agent={"type": ["string", "null"], "enum": ["claude", "opus", "codex", "antigravity", None],
                 "description": "Only if they name one (Gemini is antigravity). Else null"}),
    _tool("list_fixes", "Show the small code fixes that are running or waiting to be reviewed.", strict=False),
)
FIXES_EXAMPLES = (
    '\n- "have Codex fix the typo in README in summon" -> hand_off_fix task "fix the typo in README", project "summon", agent "codex"'
    '\n- "get Opus to sort out the flaky timer in job tracker" -> hand_off_fix task "sort out the flaky timer", project "job-tracker", agent "opus"'
    '\n- "fix my quick notes so the sync button is below refresh" -> hand_off_fix task "move the sync button below refresh", project "quick-notes", agent null'
    '\n- "this header is cut off in job tracker, fix it" -> hand_off_fix task "this header is cut off, fix it", project "job-tracker", agent null'
    '\n- "make it so that the sidebar stays open" -> hand_off_fix task "make it so that the sidebar stays open", project null, agent null'
    '\n- "change this to a dropdown" -> hand_off_fix task "change this to a dropdown", project null, agent null'
    '\n- "fix this" -> hand_off_fix task "fix this", project null, agent null'
    '\n- "just open job tracker in VS Code" -> open_project "job-tracker"'
    '\n- "show my pending fixes" -> list_fixes'
)

ALL_EXTRA_TOOLS = (*DASH_TOOLS, *CALENDAR_TOOLS, *DISCORD_TOOLS, *AI_USAGE_TOOLS,
                   *VSCODE_TOOLS, *GIT_TOOLS, *PRINTER_TOOLS, *FIXES_TOOLS)
corrections.ENUMS.update((t["name"], k) for t in (*TOOLS, *ALL_EXTRA_TOOLS) for k, v in t["input_schema"]["properties"].items()
                         if "enum" in v)
SCHEMAS = {t["name"]: t["input_schema"] for t in (*TOOLS, *ALL_EXTRA_TOOLS)}
for _row in _logged:     # all of it, not just what is recent
    memory.note(_row, SCHEMAS)
NEW_REQUEST = _tool("new_request", "The new words are a separate request, not about the earlier one.")

SYSTEM = """You route one spoken or typed request to a tool. Always call a tool; never answer in text.
The text comes from dictation, so expect misheard words when working out which tool, app, project, file or course they mean.
Searches (search_web, or a site's search with open_url), notes, reminders and messages keep the user's exact words: never
fix, shorten, reword or add to them, even if they look odd or like filler, which may be part of a name. Leave out only the
words that say what to do or where, such as "search", "on YouTube" or "add to Buy".
Use one tool per task. Only call several when the user clearly asks for several things.
Never use a near miss: if no tool really does it, use cant_do.

"this" or "that" with nothing else to refer to, "what I copied" and "clipboard" mean the copied text. You can't see it:
write {clipboard} wherever it belongs and it is filled in afterwards. "on screen" means the screen instead: use
ask_screen (or add_event / add_note with {screen} when available). For ask_screen and add_event, a bare "this" means the screen.

Examples:
- "find my ECE345 lab report" -> find_files any_of ["ece345", "ece 345"], also ["lab", "report"], extensions ["pdf", "docx"]
- "open my resume window in Word" -> open_app name "Word", window "resume"
- "close notepad window" or "quit notepad" -> close_app name "Notepad", all_windows false
- "close all my notepad windows" -> close_app name "Notepad", all_windows true
- "close this window" -> close_app name null
- "close everything" -> cant_do other
- "put this on the left" -> move_windows moves [name null, place "left", screen null]
- "put paper on my left and VS Code on my right" -> move_windows with two moves, "paper" left and "Visual Studio Code" right
- "put VS Code on my left monitor" -> move_windows place null, screen "left"
- "move Brave to the left of my main monitor" -> move_windows place "left", screen "main"
- "put VS Code on the right of my main monitor and Brave on the left" -> two moves, both screen "main"
- "put notepad on top" or "keep my notes above everything" -> pin_window on true
- "move notepad to the top" or "put notepad on the top half" -> move_windows place "top"
- "what VS Code windows do I have open" -> list_windows app "Visual Studio Code"
- "move VS Code summon to my second virtual desktop" -> move_windows moves [name "Visual Studio Code", window "summon", place null, screen null, desktop "2"]
- "bring Spotify here" -> move_windows moves [name "Spotify", place null, screen null, desktop "here"]
- "what's on my other desktop" -> list_windows app null, desktop "other"
- "take me to the third desktop" -> switch_desktop to "3"
- "close the YouTube tab" -> close_tabs which "matching", match "youtube", every false
- "close all my YouTube tabs" -> close_tabs which "matching", match "youtube", every true
- "what's 18% of 64" -> answer expression "0.18*64"
- "capital of Australia" -> answer answer "Canberra"
- "how much is a GO train to Kitchener" or "who won last night" -> search_web
- "google this error" -> search_web query "{clipboard}"
- "search this on YouTube" -> open_url "https://www.youtube.com/results?search_query={clipboard}"
- "explain this", "what does this error mean", "what does this button do", "what's that icon for", "summarize this", "translate this", "is my answer right" -> ask_screen
- "where's the export button", "how do I change the units here" or "how do I get to my API keys" -> show_me goal, their whole question
- "draft a reply" or "reply to this saying I can't make it" -> ask_screen
- "copy the text from that image" -> copy_text
- "find the file I copied the name of" -> find_files any_of ["{clipboard}"]
- "open my resume" -> find_files (a file, not an app)
- "open Reddit", with no Reddit app or bookmark in the lists -> open_url "https://www.reddit.com"
- "pull my Google Drive up for me" -> open_bookmark name "Google Drive"
- "how do I get to the ROM" -> open_maps place "the ROM", directions true, origin null, mode null
- "how do I get to dark mode in Word" -> search_web
- "make this link a bookmark called circuits notes" -> save_bookmark name "circuits notes", url "{clipboard}"
- "is it going to rain tomorrow" -> search_web "is it going to rain tomorrow"
- "only up game YouTube" -> open_url "https://www.youtube.com/results?search_query=only+up+game"
- "shut up the music" -> control_pc "play_pause"
- "shut down my laptop" -> cant_do other
- "set volume to 30" -> set_volume level 30
- "what am I hearing this through" -> audio_info device "output", show "device"
- "what mics do I have" -> audio_info device "mic", show "list"
- "am I muted" or "how loud is my mic" -> audio_info device "mic", show "volume"
- "put the sound on my headphones" -> set_audio_device device "output", name "headphones"
- "mute my mic" or "stop them hearing me" -> set_mic level null, muted true
- "mute Discord" or "shut Discord up" -> app_volume app "Discord", level null, change null, muted true
- "what's making that noise" -> app_volume app null, level null, change null, muted null
- "my left monitor is too bright" -> set_brightness level null, change -20, screen "left"
- "why is my laptop so slow" -> pc_info "usage"
- "which app is using the most memory" -> pc_info "memory"
- "is something maxing out my graphics card" -> pc_info "gpu"
- "what was the thing I copied earlier" -> show_clipboard
- "stop the YouTube video" -> control_media action "pause", app "YouTube", seconds null
- "stop my YouTube Music but keep the video going" -> control_media action "pause", app "YouTube Music", seconds null
- "pause the lofi one" -> control_media action "pause", app "lofi", seconds null
- "I missed that, back it up half a minute" -> control_media action "skip", app null, seconds -30
- "have this video run at one and a half" -> control_media action "speed", app null, seconds 1.5
- "he talks too slowly" -> control_media action "faster", app null, seconds null
- "make the night light half as strong as it goes" -> set_night_light on true, strength 50
- "flip the night light" -> set_night_light on null, strength null
- "remind me in 20 minutes to stretch" -> remind text "stretch", in_minutes "20"
- "remind me Friday at 3 to pay rent" -> remind text "pay rent", that Friday's date, time "15:00"
- "cancel my stretch reminder" -> list_reminders
- "tell me when this is done" or "tell me when this changes" -> cant_do other
- "move my dentist appointment to Friday" -> cant_do calendar
- "tell me a joke" or "another one about cats" -> tell_joke
- "show me what you're able to do" -> show_help"""


def log_click(label, request=None, **more):
    """Record a button, file or row you clicked, which shows whether a result was right. request is the log row of
    the result it was on."""
    row = {"ts": f"{dt.datetime.now():%Y%m%d_%H%M%S}", "click": label, **more}
    if request:
        row["of"] = request.get("ts")
    log(row)


def log_card(request, **row):
    """Record how a card went away, which shows whether it stays too long. Only what kind it was, never what it said.
    Discord and Muse answers have no request, so they are left out."""
    if not request or not request.get("calls"):
        return
    kind = " + ".join(f"{name} {args['show']}" if name in ("pc_info", "audio_info") and args.get("show") else name
                      for name, args in request["calls"])
    row = {"ts": f"{dt.datetime.now():%Y%m%d_%H%M%S}", "of": request.get("ts"), "kind": kind, **row}
    try:
        with _log_lock, CARDS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def pressed(result):
    """A card button did something: it can be undone, or it just was."""
    if result.undid:
        _set_undo(None, next(_numbers))
    elif result.undo:
        _set_undo(result.undo, next(_numbers))


def _remember(row, number=0):
    """Add to history by when it was asked: a slow request can finish after a newer one."""
    if number:
        row["n"] = number       # only in memory: log() leaves it out
    with _history_lock:
        at = next((i for i, r in enumerate(history) if number and r.get("n", 0) > number), len(history))
        history.insert(at, row)


def unlogged(tool, number=0):
    """Remember, for "again", that something was done, but nothing about it. Not written to the log."""
    _remember({"calls": [[tool, {}]]}, number)


def log(row, number=0):
    _remember(row, number)
    memory.note(row, SCHEMAS)
    try:
        with _log_lock, LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({k: v for k, v in row.items() if k != "n"}, ensure_ascii=False) + "\n")
    except OSError:     # a full disk or a locked file mustn't hide what the request did
        pass


def client():
    """Shared Haiku client. Importing the SDK is slow the first time, so bar.py calls this at startup."""
    global _client, _http
    with _client_lock:
        if _client is None:
            import anthropic
            import httpx2       # what the SDK is built on
            # The SDK hangs up after 5 idle seconds, and connecting again takes over 0.1 s
            _http = anthropic.DefaultHttpxClient(
                limits=httpx2.Limits(max_connections=20, max_keepalive_connections=5, keepalive_expiry=KEEP_OPEN_S))
            _client = anthropic.Anthropic(timeout=15, max_retries=1, http_client=_http)
    return _client


def connect():
    """Connect to Anthropic, so the next request doesn't wait for it. Sends no key and nothing you said, and uses no
    tokens."""
    if not connectors.anthropic_available():
        return
    try:
        host = client().base_url
        _http.head(host, timeout=3)
    except Exception:       # offline: the request itself will report it
        pass


def _first_answer(ask):
    """(what ask() returns, which try it came from). About 1 request in 25 used to hang for 10 s or more, so a slow
    one is asked again on another connection and the first answer counts. Asking does nothing by itself."""
    answers = queue.SimpleQueue()

    def attempt(number):
        try:
            answers.put((ask(), number, None))
        except Exception as e:
            answers.put((None, number, e))
    start = lambda number: threading.Thread(target=attempt, args=(number,), daemon=True).start()
    start(1)
    try:
        answer, number, error = answers.get(timeout=SECOND_TRY_S)
    except queue.Empty:
        start(2)
        answer, number, error = answers.get()
        if error:       # the other one may still answer
            answer, number, error = answers.get()
    if error:
        raise error
    return answer, number


_OPTIONAL_TOOL_SPECS = {
    **{t["name"]: (actions.dash_available, "Dash isn’t connected", "Add DASH_API_KEY to .env.")
       for t in DASH_TOOLS},
    **{t["name"]: (calendar_events.available, "Google Calendar isn’t connected",
                   "Put credentials.json here and run calendar_events.py --auth.")
       for t in CALENDAR_TOOLS},
    **{t["name"]: (discord_chats.available, "Discord isn’t connected",
                   "Install BetterDiscord, run discord_link.py --install, and enable SummonLink.")
       for t in DISCORD_TOOLS},
    **{t["name"]: (ai_usage.available, "No AI tools found",
                   "Installs automatically when Claude Code, Codex, or Antigravity is present.")
       for t in AI_USAGE_TOOLS},
    **{t["name"]: (agents.available, "VS Code isn’t installed",
                   "Install VS Code to open projects and terminals.")
       for t in VSCODE_TOOLS},
    **{t["name"]: (repos.available, "Git isn’t installed",
                   "Install Git to run git commands from the bar.")
       for t in GIT_TOOLS},
    **{t["name"]: (printer.available, "3D printer isn’t connected",
                   "Pair it in Bambu Studio or enable it in connectors.json.")
       for t in PRINTER_TOOLS},
    **{t["name"]: (fixes.available, "Small fixes aren’t available",
                   "Install Git and Claude, Codex, or Antigravity CLI to enable small fixes.")
       for t in FIXES_TOOLS},
    "ask_agent": (agents.available, "VS Code isn’t installed", "Install VS Code to ask agents."),
    "open_muse": (muse.available, "Muse isn’t connected",
                  "Load scripts/muse-probe in Brave and run muse.py --install <extension-id>."),
}


def _tool_available(name: str) -> bool:
    spec = _OPTIONAL_TOOL_SPECS.get(name)
    return spec[0]() if spec else True


def _disabled_result(name: str) -> Result:
    _, title, line = _OPTIONAL_TOOL_SPECS[name]
    return Result(title, [line], ok=False, seconds=10)


def _anthropic_missing() -> Result:
    return Result("Needs ANTHROPIC_API_KEY",
                  ["Direct commands work without it. Add ANTHROPIC_API_KEY to .env for natural-language requests."],
                  ok=False, seconds=10)


def _active_tools(fix=False):
    tools = list(TOOLS)
    if actions.dash_available():
        tools.extend(DASH_TOOLS)
    if calendar_events.available():
        tools.extend(CALENDAR_TOOLS)
    if discord_chats.available():
        tools.extend(DISCORD_TOOLS)
    if ai_usage.available():
        tools.extend(AI_USAGE_TOOLS)
    if agents.available():
        tools.extend(VSCODE_TOOLS)
    if repos.available():
        tools.extend(GIT_TOOLS)
    if printer.available():
        tools.extend(PRINTER_TOOLS)
    if fixes.available():
        tools.extend(FIXES_TOOLS)
    return tools + [NEW_REQUEST] if fix else tools


def _active_system():
    parts = [SYSTEM]
    if actions.dash_available():
        parts.append(DASH_EXAMPLES)
    if calendar_events.available():
        parts.append(CALENDAR_EXAMPLES)
    if discord_chats.available():
        parts.append(DISCORD_EXAMPLES)
    if ai_usage.available():
        parts.append(AI_USAGE_EXAMPLES)
    if agents.available():
        parts.append(VSCODE_EXAMPLES)
    if repos.available():
        parts.append(GIT_EXAMPLES)
    if printer.available():
        parts.append(PRINTER_EXAMPLES)
    if fixes.available():
        parts.append(FIXES_EXAMPLES)
    return "".join(parts)


def ask_haiku(text, fix=None, examples=True, row=None):
    """[(tool name, input)] for the request. With fix, text corrects the request described there. row is its log row."""
    now = dt.datetime.now(ZoneInfo(calendar_events.current_tz()))
    tools = _active_tools(fix)
    lines = []
    if actions.dash_available():
        # never waits for Dash, which can take 10 s to give up
        cats = [c["name"] for c in actions.categories(wait=False) if c.get("writable") or c.get("readable")]
        lines.append(f"Dash categories: {', '.join(cats or actions.CATEGORIES)}")
    lines.append(f"Installed apps: {'; '.join(dict.fromkeys(n for n, _ in actions.apps()))}")
    lines.append(f"Their bookmarks: {'; '.join(bookmarks.names())}")
    if agents.available() or repos.available():
        lines.append(f"Their projects: {'; '.join(dict.fromkeys(p.name for p in agents.project_folders()[:60]))}")
    lines.append(f"Now: {now:%A %Y-%m-%d %H:%M}")
    lines.append("Past days: " + ", ".join(f"{now - dt.timedelta(days=i):%a %Y-%m-%d}" for i in range(1, 8)))
    lines.append("Coming days: " + ", ".join(f"{now + dt.timedelta(days=i):%a %Y-%m-%d}" for i in range(15)))
    changing = "\n\n" + "\n".join(lines) + corrections.prompt(examples, allowed={t["name"] for t in tools})
    told = [a["joke"] for row in history for n, a in row.get("calls", []) if n == "tell_joke"]
    if told:    # or it tells the same one every time
        changing += "\nJokes already told, so tell a different one: " + " / ".join(told[-10:])
    # The tools and SYSTEM are the same every time, so they are cached (docs/caching.md). Keep what changes after them.
    system = [{"type": "text", "text": _active_system(), "cache_control": {"type": "ephemeral", "ttl": "1h"}},
              {"type": "text", "text": changing}]
    msg, number = _first_answer(lambda: client().messages.create(
        model=MODEL, max_tokens=2000, system=system, tools=tools,
        tool_choice={"type": "any"}, thinking={"type": "disabled"}, output_config={"effort": "low"},
        messages=[{"role": "user", "content": corrections.question(fix, text) if fix else text}]))
    if row is not None and number > 1:
        row["second_try"] = True
    calls = [(b.name, b.input) for b in msg.content if b.type == "tool_use"]
    if msg.stop_reason != "tool_use" or not calls:
        raise RuntimeError(f"Haiku gave no usable answer ({msg.stop_reason})")
    return calls


_undo = None    # takes back the last request, if it can be
_undo_at = 0    # the number of the request or button that set it
_numbers = itertools.count(1)       # counts requests and undoable buttons in the order they came
_undo_lock, _history_lock = threading.Lock(), threading.Lock()


def _last_done():
    """The calls of the latest request that did something that can be done again."""
    for row in reversed(history):
        calls = row.get("calls")
        if calls and not any(n in ("undo", "again", "cant_do", "show_help") for n, _ in calls):
            said = row.get("text", "")      # a correction ran with the first words as well, such as "add this"
            return f"{row['fix']['said']} {said}" if row.get("fix") else said, calls
    return "", []


def forget_undo(fn):
    """Its card's arrow was used, so saying "undo" mustn't run it again."""
    global _undo
    if _undo is fn:
        _undo = None


_undo_of = None, None   # what _undo was after the last request, and that request's log row


def _set_undo(fn, number, row=None):
    """What "undo" takes back from now on, unless something newer has set it already."""
    global _undo, _undo_at, _undo_of
    with _undo_lock:
        if number > _undo_at:
            _undo, _undo_at, _undo_of = fn, number, (fn, {} if row is None else row)


def undo_last():
    global _undo
    if not _undo:
        return Result("Nothing to undo", ["I can only take back the last thing, and not every kind"], ok=False)
    fn, _undo = _undo, None
    done = fn() or Result("Undone")
    if done.ok and fn is _undo_of[0]:
        _undo_of[1].pop("left", None)   # so correcting that request doesn't ask you to clean it up
    return done


def run_tool(name, args, words="", shot=None, front=None, row=None):
    """words is what was said, shot the screen as it was then, front the window you were in, row the log row."""
    if name == "watch":  # An old saved correction or "again" from before screen watching was retired.
        return Result("Screen watching is unavailable", ok=False)
    if not _tool_available(name):
        return _disabled_result(name)
    args, problem = actions.fill_screen(name, args, words, shot)
    if problem:
        return problem
    args, problem = actions.fill_clipboard(args, words)
    if problem:
        return problem
    if name == "cant_do":
        if args["needs"] == "calendar":
            if calendar_events.available():
                return Result("I can only add calendar events", ["I can’t read or change existing events."], ok=False)
            return Result("Google Calendar isn’t connected",
                          ["Put credentials.json here and run calendar_events.py --auth."], ok=False)
        if args["needs"] == "email":
            if muse.available():
                return Result("Start with “Ask Muse” for email", ok=False)
            return Result("I can’t read or send email yet", ok=False)
        return Result("I can’t do that yet", ok=False)
    if name in discord_chats.TOOLS:
        return discord_chats.run_tool(name, args)
    if name in ("open_bookmark", "save_bookmark"):
        return getattr(bookmarks, name)(**args)
    if name == "open_maps":
        return maps.open_maps(**args)
    if name in repos.TOOLS:
        return repos.run_tool(name, args, words, front)
    if name == "ask_agent":
        return agents.ask_agent(**args)
    if name == "ask_screen":
        return actions.ask_screen(words, shot)
    if name == "show_me":
        return pointing.show_me(args.get("goal") or words, shot, client())
    if name == "watch_print":
        return printer.watch_print()
    if name == "show_watches":
        return watch.show_watches()
    if name == "stop_watching":
        return watch.stop_watching(**args)
    if name == "printer_status":
        return printer.status()
    if name == "hand_off_fix":
        return fixes.hand_off(**args, said=words, front=front, shot=shot)
    if name == "list_fixes":
        return fixes.list_fixes()
    if name == "add_event":
        return actions.add_event(**args, said=words, shot=shot)
    if name == "read_schedule":
        return actions.read_schedule(**args, said=words)
    if name == "remind":
        return actions.remind(**args, said=words)
    if name == "answer":
        return actions.answer(**args, said=words)
    if name == "find_files":
        return actions.find_files(**args, said=words)
    if name == "open_project":
        return actions.open_project(**args, said=words)
    if name in ("close_app", "move_windows", "pin_window", "go_back", "close_tabs", "set_brightness"):
        return getattr(actions, name)(**args, front=front)
    if name == "undo":
        return undo_last()
    if name == "again":
        said, calls = _last_done()
        if any(n == "discord" for n, _ in calls):
            return Result("I don’t repeat Discord messages", ["Say it again in full to send another."], ok=False)
        if not calls:
            return Result("Nothing to do again", ok=False)
        row = {} if row is None else row
        return merge([_safely(row, lambda: run_tool(n, dict(a), said, shot, front)) for n, a in calls])
    return getattr(actions, name)(**args)


def _now(result):
    """A list from memory as Dash has it now: a card with several results can't update one of them later."""
    if not result.stale_refresh or result.rings:
        return result
    fresh = _safely({}, result.stale_refresh)
    return fresh if fresh.ok else result


def _quota(pool):
    """One AI tool's usage as a row, for a card with no room for its rings."""
    about = "~" if pool.get("est") else ""
    left = [f"{name} {about}{pool[key]:.0f}% left" for name, key in (("5h", "rem_5h"), ("7d", "rem_7d"))
            if pool.get(key) is not None]
    return pool["label"], pool.get("error") or " · ".join(left) or "No numbers"


def merge(results):
    """Several results on one card."""
    if len(results) == 1:
        return results[0]
    results = [_now(r) for r in results]
    if all(r.events for r in results):      # one card, one Undo for all of them
        return actions.events_result([c for r in results for c in r.events], [x for r in results for x in r.lines])
    # one heading per kind of thing, so two ticked notes are one list
    same = len({r.title for r in results}) == 1
    loose, items, lines, last = [], [], [], None
    for r in results:
        rows = [(title, detail) for title, detail, _, _ in r.entries] + r.items + [_quota(p) for p in r.rings]
        rows = rows or r.body.splitlines() or r.lines
        name = f"{r.title} · {r.hero['value']} {r.hero.get('unit', '')}".rstrip() if r.hero else r.title
        if rows:
            if not same and r.title != last:
                items.append(actions.Head(name))
            items += rows
            if r.items or r.entries or r.rings or r.body:
                lines += [x for x in r.lines if x not in lines]     # asides, under the list
            last = r.title
        else:       # the title says it all
            loose.append((actions.Done if r.ok else str)(name))
    items = loose + items    # above the headings, so none takes them for its own
    # what one of them says about the screen stays out of the log here too
    logged = results[0].logged if same else ""
    title = results[0].title if same else "Done" if all(r.ok for r in results) else "Partly done"
    merged = Result(title, lines, all(r.ok for r in results),
                    [f for r in results for f in r.files],
                    # away from its entry, a button has to say what it is for
                    [b for r in results for b in [(f"{label} “{title[:40]}”", fn) for title, _, _, buttons in r.entries
                                                  for label, fn in buttons] + r.buttons],
                    max(r.seconds for r in results), any(r.took_focus for r in results))
    undos = [r.undo for r in results if r.undo]
    if undos:
        def undo_all():
            done = [x for x in (_safely({}, fn) for fn in reversed(undos)) if x]    # one failing mustn't stop the rest
            return merge(done) if done else None
        merged.undo = undo_all
    merged.items, merged.footer = items, " · ".join(r.footer for r in results if r.footer)
    merged.link = next((r.link for r in results if r.link), "")
    merged.circle, merged.logged = next((r.circle for r in results if r.circle), None), logged
    merged.private = any(r.private for r in results)
    merged.info = any(r.info for r in results)
    merged.shows_itself = all(r.shows_itself for r in results)
    merged.audible = any(r.audible for r in results)
    if any(r.body for r in results):    # an answer is in there: scroll it all, and keep the card
        text = []
        for it in items:
            if isinstance(it, actions.Head):
                text += ([""] if text else []) + [it]
            else:
                text.append("  • " + (" · ".join(x for x in it if x) if isinstance(it, tuple) else it))
        merged.body, merged.items, merged.lines = "\n".join(text + lines), [], []
        merged.seconds = actions.reading_time(merged.body)
        merged.copy = "\n\n".join(r.copy for r in results if r.copy)
    return merged


def _safely(row, fn):
    try:
        return fn()
    except Exception as e:
        row["error"] = traceback.format_exc()
        return Result("That didn't work", [str(e)[:300]], ok=False, seconds=12)


_NUMBERS = {word: str(n) for n, words in enumerate(
    ("1 one first 1st", "2 two second 2nd", "3 three third 3rd", "4 four fourth 4th", "5 five fifth 5th",
     "6 six sixth 6th", "7 seven seventh 7th", "8 eight eighth 8th", "9 nine ninth 9th"), 1) for word in words.split()}
_NUMBERS.update(next="next", previous="previous", other="other")


def _desktop_phrase(words):
    """(tool, input) for set phrases about virtual desktops, else None."""
    which = "|".join(_NUMBERS)
    desktop = (rf"(?:(?:the |my )?(?:virtual )?desktop(?: number)? (?P<a>{which})|"
               rf"(?:the |my )?(?P<b>{which}) (?:virtual )?desktop)")
    match = lambda pattern: re.fullmatch(pattern, words)
    number = lambda m: _NUMBERS[m["a"] or m["b"]]
    move = lambda name, to: ("move_windows", {"moves": [{"name": name, "place": None, "screen": None, "desktop": to}]})
    m = match(rf"(?:(?:switch|go|change)(?: over)? to|take me to) {desktop}") or \
        match(r"(?:the )?(?P<a>next|previous) (?:virtual )?desktop(?P<b>)")
    if m:
        return "switch_desktop", {"to": number(m)}
    m = match(rf"(?:put|move|send) {THIS} (?:on|to|onto) {desktop}")
    if m:
        return move(None, number(m))
    m = match(rf"(?:what(?:['’]?s| is)|show(?: me)? what(?:['’]?s| is)) on {desktop}")
    if m and number(m) not in ("next", "previous"):
        return "list_windows", {"app": None, "desktop": number(m)}
    if match(r"what(?:['’]?s| is) on (?:my |the )?other (?:virtual )?desktops"):
        return "list_windows", {"app": None, "desktop": "other"}
    m = match(r"bring (?:my |the )?(.+?) (?:over )?(?:here|to (?:this|my current|the current) desktop)")
    if m and (actions._app_id(m[1]) or actions.nickname(m[1])):    # anything else is Haiku's to work out
        return move(m[1], "here")
    return None


UNITS = {"second": 1 / 60, "minute": 1, "hour": 60}
THIS = r"(?:this|it|this window|the window)"
# Words before "tabs" that aren't a site or subject, so they must not be looked for in the titles
NOT_A_SITE = re.compile(r"(?:these|those|this|that|remaining|extra|old|unused|inactive|duplicate|background)\b.*|"
                        r"(?:(?:web |internet )?browser|(?:google )?chrome|brave|(?:microsoft )?edge|firefox|vivaldi|opera)"
                        r"(?:['’]?s)?")
# What is left of "open a new VS Code window" or "open it in VS Code" when no project is named
NOT_A_PROJECT = re.compile(r"(?:(?:a|an|another|up|my|the|new|current|empty|blank|fresh|it|this|that|these|those|me)(?: |$))+")


def phrase_call(text):
    """(tool, input) for set phrases about help, to-dos, the schedule, windows, projects, git, tabs, volume, audio devices, brightness,
    what is playing, the PC, the clipboard, Night light, timers, sums, undo and again, else None."""
    worked_out = actions.sum_phrase(text)
    if worked_out:
        return worked_out
    words = " ".join(re.sub(r"(?<!\d)\.|\.(?!\d)|[,!?`]", " ", text.lower()).split())
    words = re.sub(r"^(?:please |can you )|(?: please)$", "", words)
    match = lambda pattern: re.fullmatch(pattern, words)
    if match(r"(?:show )?help|what can (?:you|i) (?:do|say|ask)(?: you)?"):
        return "show_help", {}
    desktop = _desktop_phrase(words)
    if desktop:
        return desktop
    if actions.dash_available():
        if match(r"(?:(?:show me )?(?:my|the) )?to[ -]?do(?:s| list)?"):
            return "read_notes", {"category": "Todo", "search": None, "open_only": False}
        if match(r"(?:(?:show me )?(?:my|the) )?buy list"):
            return "read_notes", {"category": "Buy", "search": None, "open_only": False}
        if match(r"(?:(?:show me )?(?:my|the) )?schedule(?: (?:for )?today)?|today['’]?s schedule"):
            return "read_schedule", {"date": "today", "days": 1}
    if match(r"undo(?: that| it)?|reopen (?:that|it)"):
        return "undo", {}
    if match(r"(?:do (?:that|it) )?again|repeat that"):
        return "again", {}
    if match(r"close (?:this|the) window|close window"):
        return "close_app", {"name": None, "all_windows": False, "window": None}
    if match(r"close (?:this |the |that )?tab"):
        return "close_tabs", {"which": "current", "match": None, "every": False}
    m = match(r"close all(?: of)?(?: the| my)?(?: open)?(?: (.+?))? tabs")
    if m and re.match(r"others?\b", m[1] or ""):      # Haiku has no tool for it either, and could close them all
        return "cant_do", {"needs": "other"}
    if m and not NOT_A_SITE.fullmatch(m[1] or ""):
        return "close_tabs", {"which": "matching" if m[1] else "all", "match": m[1], "every": True}
    if match(rf"(?:make {THIS} )?full ?screen"):
        return "move_windows", {"moves": [{"place": "maximize"}]}
    m = match(r"snap (?:to the )?(left|right)")
    if m:
        return "move_windows", {"moves": [{"place": m[1]}]}
    m = match(rf"(minimi[sz]e|maximi[sz]e) {THIS}") or match(r"(minimi[sz]e|maximi[sz]e)")
    if m:
        return "move_windows", {"moves": [{"place": "minimize" if m[1].startswith("min") else "maximize"}]}
    if match(rf"(?:keep {THIS} (?:on top|in front)|pin {THIS}(?: on top)?|pin (?:on|to) top|always on top|"
             rf"(?:put|keep) {THIS} on top)"):   # "on the top" and "top half" move it instead
        return "pin_window", {"on": True, "name": None}
    if match(rf"unpin(?: {THIS})?|stop keeping {THIS} on top"):
        return "pin_window", {"on": False, "name": None}
    screen = r"(left|right|main|second|other) (?:screen|monitor)"
    m = match(rf"(?:put|move|snap) {THIS} (?:on|to)(?: the| my)? (left|right|top|bottom)(?: half| side)?"
              rf"(?: of (?:the |my )?{screen})?")
    if m:
        return "move_windows", {"moves": [{"place": m[1], "screen": m[2]}]}
    m = match(rf"(?:put|move) {THIS} (?:on|to)(?: the| my)? {screen}")
    if m:
        return "move_windows", {"moves": [{"place": None, "screen": m[1]}]}
    if agents.available():
        code = r"(?:vs ?code|visual studio code)"
        m = match(rf"open(?: up)?(?: my| the)? (.+?)(?: project| folder)? in {code}") or \
            match(rf"open(?: up)?(?: a| my| the)?(?: new)? {code}(?: window| project)? (?:in|for|on) (?:my |the )?(.+?)") or \
            match(rf"open(?: up)?(?: my| the)? (.+?) {code}(?: window| project)?") or \
            match(r"open(?: up)?(?: my| the)? (.+?) project")
        if m and not NOT_A_PROJECT.fullmatch(m[1]) and actions.projects_called(m[1]):    # a name it doesn't know is Haiku's to work out
            return "open_project", {"name": m[1]}
        m = match(rf"{code}(?: window| project)?(?: in| for| on)? (?:my |the )?(.+?)(?: project| folder)?") or \
            match(rf"(?:my |the )?(.+?)(?: project| folder)?(?: in| on)? {code}")
        if m and windows._plain(m[1]) in agents._known_folders():     # just the two names, so only a sure match
            return "open_project", {"name": m[1]}
    git = repos.phrase(words)
    if git:
        return git
    if match(r"(?:go|switch) back(?: to (?:my |the )?(?:last|previous) window)?"):
        return "go_back", {}
    audio = actions.audio_phrase(words)
    if audio:
        return audio
    m = match(r"(?:set )?(?:the )?volume (?:to |at )?(\d{1,3})(?: ?%| percent)?")
    if m:
        return "set_volume", {"level": int(m[1])}
    phrases = (actions.app_volume_phrase, actions.brightness_phrase, actions.pc_info_phrase,
               *((actions.ai_usage_phrase,) if ai_usage.available() else ()),
               actions.media_phrase, actions.clipboard_history_phrase)
    for phrase in phrases:
        call = phrase(words)
        if call:
            return call
    light = r"(?:the |my )?night ?light"
    m = match(rf"(?:turn |switch )?{light} (on|off)") or match(rf"(?:turn|switch) (on|off) {light}")
    if m:
        return "set_night_light", {"on": m[1] == "on", "strength": None}
    if match(rf"toggle {light}|{light} toggle"):
        return "set_night_light", {"on": None, "strength": None}
    m = match(rf"(?:set )?{light} (?:strength )?(?:to |at )?(\d{{1,3}})(?: ?%| percent)?")
    if m:
        return "set_night_light", {"on": True, "strength": int(m[1])}
    m = match(r"(?:(?:set|start) )?(?:a |an )?(\d+(?:\.\d+)?)[ -](second|minute|hour)s? timer") or \
        match(r"(?:(?:set|start) )?(?:a )?timer for (\d+(?:\.\d+)?) (second|minute|hour)s?")
    if m:
        return "start_timer", {"minutes": float(m[1]) * UNITS[m[2]], "label": ""}
    return None


def _direct(text, search=True):
    """(calls, guessed phrase) when Haiku isn't needed, else (None, None). Without search, a path like "designs/vibe"
    isn't looked for on the disk."""
    asked = agents.parse(text)
    if asked:
        return [("ask_agent", asked)], None
    saved = corrections.replay(text)
    if saved and all(_tool_available(n) for n, _ in saved):
        return saved, None
    copied = actions.clipboard_phrase(text)
    if copied:
        return [copied], None
    if muse.asks_to_open(text):
        return [("open_muse", {})], None
    said = actions.path_phrase(text, search) or phrase_call(text) or actions.dash_phrase(text) or bookmarks.save_phrase(text) \
        or bookmarks.call(text) or maps.phrase(text) or pointing.phrase(text) or watch.phrase(text) \
        or printer.phrase(text) or fixes.phrase(text)
    if said:
        return [said], None
    phrase = actions.app_phrase(text)
    learned = actions.nickname(phrase)
    if learned:
        return [("open_app", {"name": learned})], phrase
    app = actions.exact_app(text)
    if app:
        return [("open_app", {"name": app})], None
    several = actions.open_list(text)
    if several:
        return several, None
    if actions.snip_phrase(text):
        return [("copy_text", {})], None
    action = actions.system_phrase(text)
    if action:
        return [("control_pc", {"action": action})], None
    url = actions.url_phrase(text)
    if url:
        return [("open_url", {"url": url})], None
    site = shortcuts.site_call(text)
    if site:
        return [site], None
    query = actions.web_query(text)
    if query:
        return [("search_web", {"query": query})], None
    before = memory.recall(text)     # last, so a set phrase added since wins over an old pick
    if before and all(_tool_available(n) for n, _ in before):
        return before, None
    return None, None


def _peek(text):
    """The calls as far as they are known at once. The checks below run on the thread that draws, so they use this."""
    return _direct(text, search=False)[0]


def shows_itself(text, call=None):
    """Whether it is known before running that this needs no card, so none is shown while it runs."""
    if not call and corrections.is_correction(text):
        return False
    try:
        calls = [call] if call else _peek(text)
    except Exception:     # handle() runs into it again, and reports it
        return False
    return bool(calls) and len(calls) == 1 and (
        calls[0][0] in ("search_web", "open_url", "open_bookmark", "open_maps", "set_volume", "set_night_light", "go_back", "move_windows",
                        "switch_desktop", "start_timer", "watch_print", "show_watches")
        or calls[0][0] == "set_brightness" and any(calls[0][1].get(k) is not None for k in ("level", "change"))
        or calls[0][0] == "control_pc" and calls[0][1]["action"] in actions.SILENT_ACTIONS)


# Tools that only put something on a card, and usually have it within bar.py's HOLD_MS
LOOKS = {"answer", "show_help", "show_clipboard", "list_reminders", "list_windows", "audio_info"}


def nearly_ready(text, call=None):
    """Whether the answer is a card that should come at once, so the bar can wait for it instead of showing a
    loading card. Nothing that acts on a window: the bar still has the focus then."""
    if not call and corrections.is_correction(text):
        return False
    try:
        calls = [call] if call else _peek(text)
    except Exception:     # handle() runs into it again, and reports it
        return False
    if not calls or len(calls) != 1:
        return False
    name, args = calls[0]
    return (name in LOOKS
            or name == "ai_usage" and ai_usage.has_cached_usage()
            or name == "printer_status" and printer.has_live_status()
            or name in ("read_notes", "read_schedule") and actions.has_list(name, args)
            or name == "pc_info" and (args.get("show", "usage") not in ("usage", "cpu", "gpu") or pcstats.prepared())
            or name == "control_media" and args.get("action", "info") == "info"
            or name == "run_git" and args.get("action") in ("status", "log")
            or name == "app_volume" and not args.get("app")
            or name == "set_brightness" and args.get("level") is None and args.get("change") is None)


def card_size(text, call=None):
    """How wide the answer's card will be, a key of glass.CARD_WIDTHS, so the loading card can start at that width.
    "" when it is a short message or not known yet."""
    try:
        if not call and corrections.is_correction(text):
            return ""
        if not call and (muse.parse(text) is not None or discord_chats.parse(text) is not None):
            return "list"
        calls = [call] if call else _peek(text)
    except Exception:     # handle() runs into it again, and reports it
        return ""
    if not calls:
        return ""
    if len(calls) > 1:      # merge() lists them
        return "list"
    name, args = calls[0]
    if (name in ("read_notes", "read_schedule", "add_note", "complete_note", "show_help", "answer", "ask_screen",
                 "tell_joke", "check_discord", "send_discord", "ai_usage", "printer_status", "list_fixes")
            or name == "pc_info" and args.get("show", "usage") not in ("battery", "storage")
            or name == "close_tabs" and args.get("which") != "current"
            or name == "run_git" and args.get("action") in ("status", "log")
            or name == "set_brightness" and args.get("level") is None and args.get("change") is None):
        return "list"
    if (name in ("show_clipboard", "list_reminders", "list_windows", "audio_info")
            or name == "control_media" and args.get("action", "info") == "info"
            or name == "app_volume" and not args.get("app")):
        return "text"
    return ""


def points(text, call=None):
    """Whether this will circle something on the screen, so its card stays out of the middle."""
    try:
        calls = [call] if call else _peek(text)
    except Exception:     # handle() runs into it again, and reports it
        return False
    return any(name == "show_me" for name, _ in calls or [])


def opens_pen(text, call=None):
    """Whether you draw on the screen before anything else happens."""
    try:
        calls = [call] if call else _peek(text)
    except Exception:     # handle() runs into it again, and reports it
        return False
    return any(name == "hand_off_fix" and fixes.points(text) for name, _ in calls or [])


def needs_haiku(text, call=None):
    """Whether working out the request takes Haiku, so it starts in the corner."""
    if call:
        return False
    if corrections.is_correction(text):
        return True
    try:
        # a path may be a folder, which only the request itself looks for
        return not _peek(text) and not actions.slash_path(text)
    except Exception:     # handle() runs into it again, and reports it
        return False


def _save_shot(shot, ts):
    CAPTURES.mkdir(exist_ok=True)
    path = CAPTURES / f"ask_{ts}.png"
    shot.save(path, compress_level=1)  # about 0.1 s, half the default's time
    return str(path)


def _undo_or_again(calls):
    return any(name in ("undo", "again") for name, _ in calls or [])


def _last_request():
    """The row "no, I meant ..." corrects. "Undo" and "again" are about the request before them. None after something
    kept out of the log, such as a Discord message: an older request isn't what was meant."""
    for row in reversed(history):
        if _undo_or_again(row.get("calls")):
            continue
        if row.get("text"):
            return row
        if row.get("calls"):
            return None
    return None


def muse_question(text, wrong=None):
    """The question if this is for Muse, also when it corrects something, else None."""
    words = corrections.without_meant(text)
    question = muse.parse(words)
    if not question and (wrong or words != text):   # "no, I meant Muse" asks nothing
        return None
    return question


def _reroute(text, fix, row=None):
    """(calls, is it a correction) for words said after a wrong result. calls is None for an unrelated request."""
    meant = corrections.is_correction(text)
    asked = agents.parse(corrections.without_meant(text))
    if asked:   # goes word for word; only "no, I meant ask ..." makes it a correction
        return [("ask_agent", asked)], meant
    if not connectors.anthropic_available():
        return None, None
    calls = ask_haiku(text, fix, row=row)
    if any(name == "new_request" for name, _ in calls):
        return None, False
    return calls, True


def _save(fix, calls, row, result):
    """After a corrected action works, remember it."""
    if _undo_or_again([phrase_call(fix["said"]) or ("", {})]):   # a saved pair would replace the word for good
        return
    wanted = [(name, {k: v for k, v in args.items() if k != "image"}) for name, args in calls]
    if json.dumps(wanted) in [json.dumps(t["calls"]) for t in fix["tried"]]:     # it did the wrong thing again
        result.notes.append("Not saved: that is what it did before")
        return
    pair = {"said": fix["said"], "did": fix["tried"][0]["calls"], "wanted": wanted}
    failed = [t["calls"] for t in fix["tried"][1:]]
    if failed:
        pair["failed"] = failed
    try:
        saved = corrections.add(pair)
    except OSError:
        saved = False
    if saved:
        result.saved = row["saved"] = fix["said"]
        result.notes.append(f"Saved what you meant by “{fix['said']}”")
    else:
        result.notes.append("Couldn't save it: check corrections.json")


def handle(text, call=None, shot=None, wrong=None, local=False):
    """Do the request and return a Result. Never raises. With call, run that tool instead of working it out.
    shot is the screen as an image; it is saved only if the request uses it.
    wrong is the log row of a result that text corrects; "no, I meant ..." corrects the last request.
    local: voice_commands.py heard it, which the log says so misfires can be counted."""
    # Only explicit handoffs go to Muse. Skip history, replay and screen/clipboard expansion.
    if not call and (question := muse_question(text, wrong)) is not None:
        return _safely({}, lambda: muse.ask(question))
    if not wrong and not call and corrections.is_correction(text):
        wrong = _last_request()
        if not wrong:       # nothing to correct, so it is a request of its own
            text = corrections.without_meant(text)
    number = next(_numbers)
    # Discord messages are kept out of the same things
    if not call and not wrong and (asked := discord_chats.parse(text)):
        unlogged("discord", number)
        result = _safely({}, lambda: discord_chats.run(asked))
        _set_undo(result.undo, number)      # so "undo" doesn't reach past it to an older request
        result.unlogged = True
        return result
    t0, row = time.time(), {"ts": f"{dt.datetime.now():%Y%m%d_%H%M%S}", "text": text}
    if local:
        row["local"] = True
    front = windows.front      # as it was when this was asked, whatever you do while it runs

    def go():
        calls, guess = ([call], None) if call else (None, None)
        words, fix, by_haiku = text, None, False
        if wrong and not call:
            fix = row["fix"] = corrections.chain(wrong)     # kept even if this try fails
            calls, correcting = _reroute(text, fix, row)
            by_haiku = bool(calls) and calls[0][0] != "ask_agent"
            if not correcting:
                fix, words = None, corrections.without_meant(text)
                del row["fix"]
                row["text"] = words
        if not calls:
            calls, guess = _direct(words)
            by_haiku = not calls
            if by_haiku:
                if not connectors.anthropic_available():
                    return _anthropic_missing()
                calls = ask_haiku(words, row=row)
                if len(calls) == 1 and calls[0][0] == "open_url":
                    calls = [("open_url", {"url": shortcuts.in_their_words(words, calls[0][1]["url"])})]
        if by_haiku:
            row["haiku_s"] = round(time.time() - t0, 1)
            row["caching"] = True   # rows with haiku_s but not this are from before caching
        # the same event or reminder twice is Haiku repeating itself
        calls = [c for i, c in enumerate(calls) if c[0] not in ("add_event", "remind") or c not in calls[:i]]
        if shot and calls[0][0] == "ask_agent" and agents.wants_screen(calls[0][1]["question"]):
            calls[0][1]["image"] = _save_shot(shot, row["ts"])
        row.update(calls=calls, haiku=by_haiku)
        if discord_chats.uses(calls):
            if len(calls) > 1:      # one popup, for one message
                return Result("Ask for the Discord part on its own", ["Nothing was done."], ok=False)
            fix = None      # not saved as a correction either: that would keep the message
        if fix:     # the saved pair, if any, has just been called wrong
            corrections.forget(fix["said"])
        # one failing part must not hide what the others already did
        said = f"{fix['said']} {words}" if fix else words
        results = [_safely(row, lambda: run_tool(n, a, said, shot, front, row)) for n, a in calls]
        result = merge(results)
        # events added by several calls are on one card with one Undo, so they are one thing left behind
        left = [r.changed for r in ([result] if result.events else results) if r.changed]
        if left:
            row["left"] = left
        if fix:
            # undo what the app can: a nickname the wrong guess taught it
            if wrong.get("learned"):
                actions.learn(wrong["learned"], None, replace=True)
            result.notes += [f"Still to clean up: {x}" for x in wrong.get("left", [])]
            if result.ok:
                _save(fix, calls, row, result)
        elif by_haiku and result.ok and len(calls) == 1 and calls[0][0] == "open_app" and \
                not calls[0][1].get("new_window") and \
                not calls[0][1].get("window"):
            guess = actions.app_phrase(words)
            if actions.learn(guess, calls[0][1]["name"]):
                row["learned"] = guess
                result.lines.append(f"“{guess}” will open this from now on")
        if result.ok and guess and by_haiku:
            result.guess, result.seconds = guess, 6
        return result
    result = _safely(row, go)
    if not (result.quiet or result.phrases):     # looking at the examples leaves "undo" as it was
        _set_undo(result.undo, number, row)     # only the latest request can be taken back
    calls = row.get("calls", [])
    if discord_chats.uses(calls) or (all(name == "cant_do" for name, _ in calls)     # or Haiku failed
                                     and discord_chats.looks_like(corrections.without_meant(text))):
        unlogged("discord", number)
        result.unlogged = True
        return result
    row.update(ok=result.ok, title=result.logged or result.title, s=round(time.time() - t0, 1))
    result.request = row
    log(row, number)
    return result
