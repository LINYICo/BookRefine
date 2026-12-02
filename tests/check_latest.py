import json
import subprocess
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path
from urllib.request import Request, urlopen

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_sdist_filename, parse_wheel_filename
from packaging.version import Version


def latest_release(name: str) -> Version:
    request = Request(f"https://pypi.org/simple/{name}/", headers={"Accept": "application/vnd.pypi.simple.v1+json"})
    with urlopen(request, timeout=30) as response:
        files = json.load(response)["files"]
    stable = set()
    for file in files:
        if file.get("yanked"):
            continue
        filename = file["filename"]
        if filename.endswith(".whl"):
            _, release, _, _ = parse_wheel_filename(filename)
        elif filename.endswith((".tar.gz", ".zip")):
            _, release = parse_sdist_filename(filename)
        else:
            continue
        if not release.is_prerelease:
            stable.add(release)
    if not stable:
        raise ValueError("no stable distribution files on PyPI")
    return max(stable)


def main() -> int:
    config_path = Path(__file__).resolve().parents[1] / "bookrefine/pyproject.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    requirements = config["project"]["dependencies"] + config["dependency-groups"]["dev"]
    failed = False
    for requirement in map(Requirement, requirements):
        if requirement.marker is not None and not requirement.marker.evaluate():
            continue
        name = canonicalize_name(requirement.name)
        installed = Version(version(name))
        try:
            latest = latest_release(name)
        except (OSError, ValueError, KeyError) as exc:
            print(f"{name}: could not determine the latest stable PyPI release ({exc}).", file=sys.stderr)
            failed = True
            continue
        print(f"{name}: installed {installed}, latest stable on PyPI {latest}", flush=True)
        if installed == latest:
            continue

        failed = True
        result = subprocess.run(
            [
                "uv",
                "pip",
                "compile",
                str(config_path),
                "--group",
                f"{config_path}:dev",
                "--python",
                sys.executable,
                "--prerelease",
                "disallow",
                "--constraints",
                "-",
            ],
            input=f"{name}=={latest}\n",
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if result.returncode:
            print(f"Could not resolve {name}=={latest} with the current Python and dependencies:", file=sys.stderr)
            print(result.stderr.strip(), file=sys.stderr)
        else:
            print(f"{name}=={latest} resolves on this runner. Review the uv project resolution.", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
