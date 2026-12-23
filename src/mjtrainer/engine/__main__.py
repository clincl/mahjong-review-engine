"""python -m mjtrainer.engine LOG.xml --player NAME (or --seat N): the review as JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog=__package__, description="Review one Tenhou log.")
    p.add_argument("log", type=Path, help="a Tenhou mjlog (XML); its file name is the game's id")
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--player", help="the display name of the player to judge")
    who.add_argument("--seat", type=int, choices=range(4), help="or their seat")
    p.add_argument("-o", "--out", type=Path, help="write the review here instead of printing it")
    args = p.parse_args(argv)

    from .convert import UnsupportedGame, parse
    from .review import Reviewer

    try:
        game = parse(args.log.read_bytes())
    except UnsupportedGame as e:
        sys.exit(f"cannot review this game: {e}")
    if args.player is not None and args.player not in game.names:
        sys.exit("that player is not in the game")
    name = args.player if args.player is not None else game.names[args.seat]
    text = json.dumps(Reviewer().review_file(args.log, name), ensure_ascii=False)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
