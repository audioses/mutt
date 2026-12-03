"""Self-update from the GitHub releases of audioses/mutt.

The release workflow writes ``mutt/_build.py`` (``BUILD = <run number>``)
before PyInstaller runs, and tags the release ``v<run number>``, so "newer"
is a plain integer comparison. A copy run from source has no build number
and never updates itself: git does that.
"""
import os
import subprocess
import sys
import tempfile
import threading
import zipfile

import requests

RELEASES_API = "https://api.github.com/repos/audioses/mutt/releases/latest"
ASSET_NAME = "MUTT-windows.zip"

try:
    from mutt._build import BUILD as CURRENT_BUILD
except ImportError:
    CURRENT_BUILD = None


def parse_release(data: dict):
    """``(build, zip_url)`` from a GitHub release payload, or ``None``."""
    tag = str(data.get("tag_name") or "").lstrip("vV")
    if not tag.isdigit():
        return None
    url = next((a.get("browser_download_url") for a in data.get("assets") or []
                if a.get("name") == ASSET_NAME), None)
    return (int(tag), url) if url else None


def fetch_latest():
    resp = requests.get(RELEASES_API, timeout=10,
                        headers={"Accept": "application/vnd.github+json"})
    resp.raise_for_status()
    return parse_release(resp.json())


def install_script(new_dir: str, install_dir: str, work_dir: str, pid: int) -> str:
    """PowerShell that waits for MUTT to exit, copies the new build over the
    old one (user files the zip doesn't carry are left alone) and restarts it."""
    q = lambda p: "'" + p.replace("'", "''") + "'"
    return f"""$ErrorActionPreference = 'SilentlyContinue'
Wait-Process -Id {pid} -Timeout 120
robocopy {q(new_dir)} {q(install_dir)} /E /IS /IT /R:10 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) {{
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show("The MUTT update could not be copied into " + {q(install_dir)} + ". The download is kept in " + {q(new_dir)} + "; copy it over by hand.", 'MUTT update') | Out-Null
    exit 1
}}
Start-Process -FilePath (Join-Path {q(install_dir)} 'MUTT.exe') -WorkingDirectory {q(install_dir)}
Remove-Item -LiteralPath {q(work_dir)} -Recurse -Force
"""


def check_for_updates(frame, silent: bool) -> None:
    """Look for a newer build off the UI thread. ``silent`` (startup) says
    nothing unless there is an update; the menu command always answers."""
    import wx

    if CURRENT_BUILD is None or not getattr(sys, "frozen", False):
        if not silent:
            wx.MessageBox("This copy of MUTT runs from source, so it updates through git, "
                          "not through the updater.", "Check for Updates", wx.OK | wx.ICON_INFORMATION)
        return

    def worker():
        try:
            latest = fetch_latest()
        except Exception as exc:  # noqa: BLE001
            if not silent:
                wx.CallAfter(wx.MessageBox, f"Could not reach GitHub to check for updates:\n{exc}",
                             "Check for Updates", wx.OK | wx.ICON_WARNING)
            return
        if latest and latest[0] > CURRENT_BUILD:
            wx.CallAfter(_offer_update, frame, *latest)
        elif not silent:
            wx.CallAfter(wx.MessageBox, f"You have the latest MUTT, build {CURRENT_BUILD}.",
                         "Check for Updates", wx.OK | wx.ICON_INFORMATION)

    threading.Thread(target=worker, daemon=True).start()


def _offer_update(frame, build: int, url: str) -> None:
    import wx

    answer = wx.MessageBox(
        f"MUTT build {build} is available. You have build {CURRENT_BUILD}.\n\n"
        "Download and install it now? MUTT will close and restart; "
        "work you have not saved comes back through autosave recovery.",
        "Update available", wx.YES_NO | wx.ICON_QUESTION, frame)
    if answer != wx.YES:
        return

    work_dir = tempfile.mkdtemp(prefix="mutt_update_")
    zip_path = os.path.join(work_dir, ASSET_NAME)
    progress = wx.ProgressDialog("Downloading update", f"Downloading MUTT build {build}...",
                                 maximum=100, parent=frame,
                                 style=wx.PD_APP_MODAL | wx.PD_CAN_ABORT | wx.PD_AUTO_HIDE)
    try:
        with requests.get(url, stream=True, timeout=30) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(zip_path, "wb") as fh:
                for chunk in resp.iter_content(1 << 20):
                    fh.write(chunk)
                    done += len(chunk)
                    pct = min(99, done * 100 // total) if total else 50
                    if not progress.Update(pct, f"Downloaded {done >> 20} of {total >> 20} MB")[0]:
                        progress.Destroy()
                        wx.MessageBox("Update cancelled.", "Update", wx.OK | wx.ICON_INFORMATION, frame)
                        return
        progress.Update(99, "Unpacking...")
        new_dir = os.path.join(work_dir, "new")
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(new_dir)  # extractall drops absolute and ".." member paths
        os.remove(zip_path)
        if not os.path.isfile(os.path.join(new_dir, "MUTT.exe")):
            raise RuntimeError("the downloaded zip has no MUTT.exe")
    except Exception as exc:  # noqa: BLE001
        progress.Destroy()
        wx.MessageBox(f"The update could not be downloaded:\n{exc}", "Update failed",
                      wx.OK | wx.ICON_ERROR, frame)
        return
    progress.Destroy()

    install_dir = os.path.dirname(sys.executable)
    script = os.path.join(work_dir, "install.ps1")
    with open(script, "w", encoding="utf-8-sig") as fh:  # BOM: PowerShell 5.1 reads ö in paths
        fh.write(install_script(new_dir, install_dir, work_dir, os.getpid()))
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", script],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True,
    )
    frame.keep_autosave_on_close = True
    frame.Close(True)
