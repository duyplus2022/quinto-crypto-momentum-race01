"""Sandbox entrypoint for Quinto Crypto Momentum (predicted-crypto-race-01).

The make.fun grading sandbox runs offline with no environment secrets, so
this program does exactly one thing: it copies the bind-by-receipt file
PREDICTED.json from the bot directory to the output directory.  The live
trading bot (bot.py) runs on the entrant's own machine against
https://api.predicted.gg and is never executed inside the sandbox.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def locate_bind_file() -> Path | None:
    """Find PREDICTED.json: MAKEFUN_BOT_DIR first, then /bot, then here."""
    candidates: list[Path] = []
    bot_dir = os.environ.get("MAKEFUN_BOT_DIR", "").strip()
    if bot_dir:
        candidates.append(Path(bot_dir))
    candidates.append(Path("/bot"))
    candidates.append(Path(__file__).resolve().parent)
    for folder in candidates:
        probe = folder / "PREDICTED.json"
        if probe.is_file():
            return probe
    return None


def main() -> int:
    source = locate_bind_file()
    if source is None:
        print("PREDICTED.json not found in bot directory", file=sys.stderr)
        return 1
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / "PREDICTED.json"
    shutil.copyfile(source, target)
    print(f"copied {source} -> {target} ({target.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
