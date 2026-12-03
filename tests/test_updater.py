"""The updater reads GitHub's latest release and installs it with a PowerShell
script that waits for MUTT to exit, copies the new files over and restarts."""
import os
import shutil
import subprocess
import sys

import pytest

from mutt import updater


def test_parse_release():
    data = {"tag_name": "v57", "assets": [
        {"name": "other.zip", "browser_download_url": "x"},
        {"name": "MUTT-windows.zip", "browser_download_url": "https://example/MUTT-windows.zip"}]}
    assert updater.parse_release(data) == (57, "https://example/MUTT-windows.zip")
    assert updater.parse_release({"tag_name": "v57", "assets": []}) is None
    assert updater.parse_release({"tag_name": "nightly", "assets": data["assets"]}) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows installer script")
def test_install_script_copies_over_and_keeps_user_files(tmp_path):
    work = tmp_path / "wörk"  # non-ASCII, like C:\Users\ömer
    new, install = work / "new", tmp_path / "MUTT ınstall"
    (new / "sub").mkdir(parents=True)
    install.mkdir()
    (new / "sub" / "lib.txt").write_text("new")
    (install / "sub").mkdir()
    (install / "sub" / "lib.txt").write_text("old")
    (install / "config.json").write_text("mine")
    # A harmless real exe for the restart step.
    shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "hostname.exe"), new / "MUTT.exe")

    gone = subprocess.Popen([sys.executable, "-c", "pass"]); gone.wait()
    script = work / "install.ps1"
    script.write_text(updater.install_script(str(new), str(install), str(work), gone.pid), encoding="utf-8-sig")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                   check=True, timeout=120)

    assert (install / "sub" / "lib.txt").read_text() == "new"
    assert (install / "config.json").read_text() == "mine"
    assert (install / "MUTT.exe").exists()
    assert not work.exists()
