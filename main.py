"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

The live trading bot is bot.py, run by the entrant against
predicted.gg. Nothing else written here is scored.
"""
import shutil
from pathlib import Path


def main() -> None:
    source = Path("/bot/PREDICTED.json")
    if not source.exists():
        source = Path(__file__).with_name("PREDICTED.json")
    target = Path("/output/PREDICTED.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


if __name__ == "__main__":
    main()
