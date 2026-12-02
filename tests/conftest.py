from pathlib import Path

import pytest


def pytest_addoption(parser):
    parser.addoption("--release-zip", type=Path, help="Run release acceptance against the specified BookRefine.zip.")


@pytest.fixture
def release_zip(pytestconfig) -> Path:
    archive = pytestconfig.getoption("--release-zip")
    if archive is None:
        pytest.skip("Release acceptance requires --release-zip from tests/check.sh.")
    assert archive.is_file(), f"Release ZIP does not exist: {archive}"
    return archive
