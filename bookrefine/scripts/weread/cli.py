"""JSON command line for the BookRefine skill."""

import argparse
import os
import sys

from ..cli_support import ArgumentParser, CommandError, print_error, print_result
from . import auth
from .client import SEARCH_SCOPES, WeReadClient


def main(argv=None):
    parser = ArgumentParser(prog="weread")
    commands = parser.add_subparsers(dest="command", required=True)
    auth_commands = commands.add_parser("auth").add_subparsers(dest="action", required=True)
    auth_commands.add_parser("set").add_argument(
        "--terminal", action="store_true", help="Enter the API key in a hidden terminal prompt."
    )
    auth_commands.add_parser("verify")
    auth_commands.add_parser("clear")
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
                auth.configure_key(terminal=params["terminal"])
                result = {"stored": "macOS Keychain"}
            elif action == "clear":
                auth.clear_key()
                result = {"cleared": "macOS Keychain", "environment_present": "WEREAD_API_KEY" in os.environ}
            else:
                verification = WeReadClient(auth.read_key()).search("book", "Verify book search access", count=1)
                result = {"verified": True}
                if "upgrade_info" in verification["data"]:
                    result["upgrade_info"] = verification["data"]["upgrade_info"]
        else:
            result = getattr(WeReadClient(auth.read_key()), command)(**params)
    except CommandError as exc:
        print_error(exc, command)
        return 1
    except KeyboardInterrupt:
        print_error(CommandError("Operation cancelled.", "CANCELLED"), command)
        return 1
    print_result(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
