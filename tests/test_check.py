import shutil
import subprocess
from pathlib import Path

CHECK_SCRIPT = Path(__file__).with_name("check.sh")


def test_check_rejects_a_script_that_differs_from_the_git_snapshot(tmp_path):
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    script = tmp_path / "tests/check.sh"
    script.parent.mkdir()
    shutil.copyfile(CHECK_SCRIPT, script)
    subprocess.run(["git", "add", "tests/check.sh"], cwd=tmp_path, check=True)
    tree = subprocess.check_output(["git", "write-tree"], cwd=tmp_path, text=True).strip()
    with script.open("a") as handle:
        handle.write("\ntrue\n")

    result = subprocess.run(["sh", str(script), tree], cwd=tmp_path, capture_output=True, text=True, timeout=20)

    assert result.returncode == 1
    assert "Run the check script from the Git snapshot you want to test." in result.stderr
    assert not (tmp_path / "BookRefine.zip").exists()
