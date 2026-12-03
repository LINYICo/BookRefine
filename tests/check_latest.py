import json
import sys
import tomllib
from importlib.metadata import PackageNotFoundError, version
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
    names = {
        canonicalize_name(requirement.name)
        for requirement in map(Requirement, requirements)
        if requirement.marker is None or requirement.marker.evaluate()
    }
    failed = False
    for name in sorted(names):
        try:
            installed = Version(version(name))
            latest = latest_release(name)
        except PackageNotFoundError:
            print(f"{name}: not installed. Run uv sync and rerun the audit.", file=sys.stderr)
            failed = True
            continue
        except (OSError, ValueError, KeyError) as exc:
            print(f"{name}: could not determine the latest stable PyPI release ({exc}).", file=sys.stderr)
            failed = True
            continue
        print(f"{name}: installed {installed}, latest stable on PyPI {latest}", flush=True)
        if installed != latest:
            failed = True
            print(f"{name}: update with uv and rerun the audit.", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
