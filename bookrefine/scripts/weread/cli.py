"""JSON command line for the BookRefine skill."""

import argparse
import json
import os
import sys

from . import auth
from .client import SEARCH_SCOPES, WeReadClient


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '{"error":"Invalid arguments. Use --help for usage."}\n')


def main(argv=None):
    parser = Parser(prog="weread")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("auth").add_argument("action", choices=["set", "verify", "clear"])
    commands.add_parser("book").add_argument("book_id")
    search = commands.add_parser("search")
    search.add_argument("keyword")
    search.add_argument("--context", required=True)
    search.add_argument("--scope", type=int, choices=SEARCH_SCOPES, default=argparse.SUPPRESS)
    search.add_argument("--count", type=int)
    search.add_argument("--cursor", type=int)
    search.add_argument("--seen-cursor", dest="seen_cursors", type=int, action="append", default=[])
    params = vars(parser.parse_args(argv))
    command = params.pop("command")
    try:
        if command == "auth":
            action = params["action"]
            if action == "set":
                auth.configure_key()
                result = {"stored": "macOS Keychain"}
            elif action == "clear":
                auth.clear_key()
                result = {"cleared": "macOS Keychain", "environment_present": "WEREAD_API_KEY" in os.environ}
            else:
                WeReadClient(auth.read_key()).search("book", "Verify book search access", count=1)
                result = {"verified": True}
        else:
            result = getattr(WeReadClient(auth.read_key()), command)(**params)
    except auth.WeReadError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
