"""Shared environment isolation for external tools."""

import os


def process_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("WEREAD_API_KEY", None)
    return env
