"""Example phrases for the "What can you do?" card.

To add a feature, add a tuple of its wordings to an area (or add an area). The card shows one wording per feature.
Every wording must really work when sent as it is, so try a new one in the bar first.
"""
import random

STAPLES = [     # always on the card; only the wording changes
    ("dentist Tuesday at 3", "add dentist Tuesday at 3 to my calendar", "put a dentist appointment on Tuesday at 3"),
    ("explain this", "what does this mean?", "help me understand this"),
    ("remind me in 20 minutes to stretch", "remind me to stretch in 20 minutes", "in 20 minutes, remind me to stretch"),
]
RANDOM = 5      # how many more, each from a different area

BANK = {
    "Apps and windows": [
        ("open notepad", "open calculator"),
        ("close notepad", "close all my notepad windows"),
        ("close this window",),
        ("put this on the left", "minimize this", "maximize this"),
        ("put Notepad on my left and Calculator on my right", "minimize Calculator"),
        ("keep this on top", "pin this"),
        ("go back", "switch back"),
        ("what windows do I have open",),
    ],
    "Tabs and projects": [
        ("close this tab",),
        ("close all my YouTube tabs", "close the YouTube tab"),
        ("open the summon project", "open my summon in VS Code"),
        ("git status in summon", "git pull summon"),
        ("open a terminal in summon",),
    ],
    "Files and web": [
        ("find my tax return", "find my resume"),
        ("google best ramen near campus", "search for cheap flights to Vancouver"),
        ("search YouTube for lofi beats", "YouTube how to solder"),
        ("is it going to snow tomorrow", "when is the next full moon"),
        ("open Google Drive", "open YouTube", "new Google Doc"),
        ("bookmark this as my notes",),
        ("directions to the airport by transit", "how long does it take to walk to the library"),
        ("open github.com",),
    ],
    "Virtual desktops": [
        ("switch to desktop 2", "next desktop"),
        ("move this to desktop 2", "move this to the next desktop"),
        ("bring Notepad here",),
        ("what's on my other desktop?", "what's on desktop 2"),
    ],
    "Audio devices": [
        ("what's my current output device", "which mic am I using"),
        ("what audio output devices are there", "list my mics"),
        ("use my headphones", "switch output to the monitor"),
        ("what's my volume", "check my mic volume"),
        ("mute my mic", "am I muted?", "mic volume 70"),
    ],
    "Sound and PC": [
        ("volume up", "mute"),
        ("pause", "next song"),
        ("pause my YouTube Music", "pause the video", "resume my music"),
        ("volume 30", "set the volume to 50"),
        ("volume mixer", "what's making noise", "which apps are playing sound"),
        ("mute YouTube", "YouTube volume 30"),
        ("brightness 40", "dim my left monitor", "what's my brightness"),
        ("what's playing", "go back 30 seconds", "skip ahead 1 minute"),
        ("1.5x speed", "normal speed", "go to the video"),
        ("what's using my RAM", "CPU usage", "PC stats"),
        ("what are my PC specs", "how much battery do I have", "how much storage is left"),
        ("night light on", "toggle night light", "night light 40%"),
        ("lock my pc", "put my PC to sleep", "hibernate"),
    ],
    "Answers": [
        ("what's 18% of 64", "5 miles in km", "what's 320 x 3"),
        ("capital of Australia", "how many bones are in the human body"),
        ("tell me a joke", "tell me a joke about cats"),
    ],
    "Screen and clipboard": [
        ("summarize this", "translate this"),
        ("draft a reply",),
        ("copy text",),
        ("where's the settings button", "where should I click to change the settings"),
        ("what's on my clipboard", "what did I copy before this"),
        ("add this to my calendar", "save this event to my calendar"),
        ("add what I copied to my calendar",),
        ("google this", "open this link"),
        ("add this to Buy", "add the item on screen to Buy"),
    ],
    "Lists and reminders": [
        ("add toothpaste to Buy", "remind me to email Alex"),
        ("I bought the toothpaste",),
        ("what's on my to-do list", "show my Buy list"),
        ("what's my schedule tomorrow", "what's on my schedule today"),
        ("set a 10 minute timer", "timer for 25 minutes"),
        ("remind me Friday at 3 to pay rent",),
        ("what reminders do I have", "show my reminders"),
    ],
    "Discord": [
        ("tell Alex I'm running late", "message Alex I'm on my way"),
        ("any new Discord messages?", "did anyone message me?"),
        ("did Alex message me?", "what did Alex say?"),
    ],
    "Other assistants": [
        ("ask Claude why this test is failing", "ask Codex what this function does"),
        ("ask Muse to summarize my last chat",),
        ("AI usage", "what's my Claude usage?", "how much Antigravity do I have left?"),
    ],
    "Undo and repeat": [
        ("undo", "reopen that"),
        ("again", "do that again"),
    ],
}


CORE_STAPLES = [
    ("open notepad", "open calculator"),
    ("volume 30", "set the volume to 50"),
    ("set a 10 minute timer", "timer for 25 minutes"),
]


def _pick_wording(wordings, last):
    fresh = [w for w in wordings if w not in last]
    return random.choice(fresh or wordings)


def pick(last=()):
    """(phrases for one card, what to skip on the next one). Those in last are skipped,
    so each staple gets a different wording."""
    import actions
    import agents
    import ai_usage
    import calendar_events
    import connectors
    import discord_chats
    import fixes
    import muse
    import printer
    import repos

    has_ai = connectors.anthropic_available()
    has_cal = calendar_events.available()
    has_dash = actions.dash_available()
    has_muse = muse.available()
    has_discord = discord_chats.available()
    has_usage = ai_usage.available()
    has_vscode = agents.available()
    has_git = repos.available()

    staple_sets = [
        STAPLES[0] if (has_ai and has_cal) else CORE_STAPLES[0],
        STAPLES[1] if has_ai else CORE_STAPLES[1],
        STAPLES[2] if has_ai else CORE_STAPLES[2],
    ]
    staples = [_pick_wording(wordings, last) for wordings in staple_sets]

    bank = {}
    for area, features in BANK.items():
        if area == "Discord":
            if has_discord:
                bank[area] = list(features)
            continue
        if area == "Apps and windows":
            keep = [f for f in features if not (
                not has_ai and f[0] in (
                    "close notepad",
                    "put Notepad on my left and Calculator on my right",
                    "what windows do I have open",
                )
            )]
            if keep:
                bank[area] = keep
            continue
        if area == "Tabs and projects":
            keep = []
            for f in features:
                if ("summon project" in f[0] or "terminal in" in f[0]) and not has_vscode:
                    continue
                if "git status" in f[0] and not has_git:
                    continue
                if not has_ai and f[0] == "close all my YouTube tabs":
                    keep.append(("close all my YouTube tabs",))
                else:
                    keep.append(f)
            if keep:
                bank[area] = keep
            continue
        if area == "Files and web":
            keep = [f for f in features if not (
                ("find my tax return" in f[0] or "is it going to snow" in f[0]) and not has_ai
            )]
            if keep:
                bank[area] = keep
            continue
        if area == "Sound and PC":
            keep = [f for f in features if not ("1.5x speed" in f[0] and not has_muse)]
            if keep:
                bank[area] = keep
            continue
        if area == "Answers":
            keep = [f for f in features if not (("capital of" in f[0] or "tell me a joke" in f[0]) and not has_ai)]
            if keep:
                bank[area] = keep
            continue
        if area == "Screen and clipboard":
            keep = [f for f in features if not (
                ("summarize this" in f[0] or "draft a reply" in f[0] or "where's the settings" in f[0]) and not has_ai
                or ("add this to my calendar" in f[0] or "add what I copied to my calendar" in f[0]) and not (has_ai and has_cal)
                or "add this to Buy" in f[0] and not (has_ai and has_dash)
            )]
            if keep:
                bank[area] = keep
            continue
        if area == "Lists and reminders":
            keep = [f for f in features if not (
                ("add toothpaste" in f[0] or "I bought" in f[0] or "to-do list" in f[0] or "schedule tomorrow" in f[0]) and not has_dash
                or ("remind me Friday" in f[0] or "what reminders do I have" in f[0]) and not has_ai
            )]
            if keep:
                bank[area] = keep
            continue
        if area == "Other assistants":
            keep = [f for f in features if not (
                "ask Claude" in f[0] and not has_vscode
                or "ask Muse" in f[0] and not has_muse
                or "AI usage" in f[0] and not has_usage
            )]
            if keep:
                bank[area] = keep
            continue
        bank[area] = list(features)

    if printer.available():
        bank["3D printer"] = [
            ("how's my print", "printer status", "is my print done"),
            ("tell me when my print is done",),
        ]
    if fixes.available():
        bank["Small fixes"] = [
            ("show my fixes", "pending fixes"),
            ("hand off a fix in summon: fix typo in README",),
        ]
    chosen = []
    for area in random.sample(list(bank), len(bank)):
        fresh = [feature for feature in bank[area] if feature not in last]
        if fresh and len(chosen) < RANDOM:
            chosen.append(random.choice(fresh))
    return staples + [random.choice(feature) for feature in chosen], chosen + staples
