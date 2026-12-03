import argparse
import json
import sys
from typing import Never


def print_error(error: Exception | str) -> None:
    print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        print_error("Invalid arguments. Use --help for usage.")
        self.exit(2)
