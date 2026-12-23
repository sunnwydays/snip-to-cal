"""Try agents.py without the bar: fill in a question for an agent in VS Code. Never sends it.

    python scripts/try_ask_agent.py "ask Claude in snip-to-cal why is this broken?" [--user-data-dir DIR]
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agents  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("request")
ap.add_argument("--image", help="path to add to the question")
ap.add_argument("--user-data-dir", help="for testing in a separate VS Code instance")
args = ap.parse_args()
agents.user_data_dir = args.user_data_dir
asked = agents.parse(args.request) or sys.exit("Start with: ask Claude, ask Codex or ask Gemini")
t0 = time.time()
result = agents.ask_agent(**asked, image=args.image)
print(asked, result.title, *result.lines, f"({time.time() - t0:.1f}s)", sep="\n")
sys.exit(0 if result.ok else 1)
