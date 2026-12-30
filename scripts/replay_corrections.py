"""Sends every saved correction's first words to Haiku and lists those that now come out differently.
Runs no tool and writes nothing. Leaves out what Summon saved by itself, which Haiku isn't shown and got wrong.

.venv\\Scripts\\python scripts\\replay_corrections.py [--no-examples]

--no-examples leaves the saved pairs out of Haiku's prompt, to see what it gets right without them.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv

import actions
import corrections
import router


def plain(calls):
    """Calls without empty inputs, capitals or order, so only real differences count."""
    def value(v):
        if isinstance(v, str):
            return v.casefold().strip()
        return sorted(map(value, v)) if isinstance(v, list) else v
    return sorted((name, sorted((k, value(v)) for k, v in args.items() if v not in (None, "", [], False)))
                  for name, args in calls)


def main():
    load_dotenv(ROOT / ".env")
    actions.categories()    # requests don't wait for these
    pairs = [p for p in corrections.pairs() if "auto" not in p]
    wrong = 0
    for p in pairs:
        try:
            got = router.ask_haiku(p["said"], examples="--no-examples" not in sys.argv)
        except Exception as e:
            got, error = None, str(e)[:200]
        if got is None or plain(got) != plain(p["wanted"]):
            wrong += 1
            print(f"“{p['said']}”\n  wanted: {corrections.describe(p['wanted'])}\n  now:    "
                  f"{error if got is None else corrections.describe(got)}")
    print(f"{wrong} of {len(pairs)} came out differently")


if __name__ == "__main__":
    main()
