import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from version import CHANNEL, GITHUB_REPO, VERSION, parse_version

SCRIPT_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))

PRESERVE_NAMES = {
    "deck_config.json",
    "deck_usage.json",
    "deck_apps.json",
    "icon_cache",
    ".git",
    "__pycache__",
    "_update_tmp",
}


def check_for_update(repo=GITHUB_REPO, current_version=VERSION, channel=CHANNEL):
    """Query GitHub Releases and filter strictly by channel ('prerelease' vs 'release')."""
    url = f"https://api.github.com/repos/{repo}/releases?per_page=20"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"StartDeck/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            releases = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {
                "ok": True,
                "current": current_version,
                "latest": current_version,
                "channel": channel,
                "has_update": False,
                "release_url": f"https://github.com/{repo}/releases",
                "notes": "No releases published yet.",
                "download_url": "",
            }
        return {"ok": False, "error": f"GitHub API HTTP {e.code}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}

    if not isinstance(releases, list):
        return {"ok": False, "error": "Unexpected GitHub response"}

    want_pre = (channel == "prerelease")
    candidates = [
        r for r in releases
        if isinstance(r, dict) and not r.get("draft") and bool(r.get("prerelease")) == want_pre
    ]
    if not candidates:
        return {
            "ok": True,
            "current": current_version,
            "latest": current_version,
            "channel": channel,
            "has_update": False,
            "release_url": f"https://github.com/{repo}/releases",
            "notes": f"No {channel} builds found.",
            "download_url": "",
        }

    candidates.sort(key=lambda r: parse_version(r.get("tag_name", "")), reverse=True)
    best = candidates[0]
    latest_tag = best.get("tag_name", "").lstrip("vV")
    has_update = parse_version(latest_tag) > parse_version(current_version)

    download_url = ""
    for asset in best.get("assets") or []:
        name = (asset.get("name") or "").lower()
        if name.endswith(".zip") and "startdeck" in name:
            download_url = asset.get("browser_download_url", "")
            break
    if not download_url:
        for asset in best.get("assets") or []:
            if (asset.get("name") or "").lower().endswith(".zip"):
                download_url = asset.get("browser_download_url", "")
                break
    if not download_url:
        download_url = best.get("zipball_url", "")

    return {
        "ok": True,
        "current": current_version,
        "latest": latest_tag or current_version,
        "channel": channel,
        "has_update": has_update,
        "release_url": best.get("html_url", f"https://github.com/{repo}/releases"),
        "notes": (best.get("body") or "")[:600],
        "download_url": download_url,
    }


def spawn_apply_update(download_url):
    """Launch updater in a detached process so tray/server can exit cleanly."""
    if not download_url:
        return False
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0)
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--apply-update", download_url]
    else:
        exe_dir = os.path.dirname(sys.executable)
        exe_name = os.path.basename(sys.executable).replace("pythonw", "python")
        candidate = os.path.join(exe_dir, exe_name)
        py_exe = candidate if os.path.exists(candidate) else sys.executable
        cmd = [py_exe, os.path.abspath(__file__), "--apply", download_url]
    subprocess.Popen(
        cmd,
        cwd=SCRIPT_DIR,
        creationflags=flags,
        close_fds=True,
    )
    return True


def _stop_running_deck():
    if os.name != "nt":
        return
    ps = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match 'python' -and $_.CommandLine -match 'deck_tray\\.py|deck\\.py' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
        "Get-Process sensor_helper,audio_helper -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    )
    time.sleep(1.2)


def _copy_tree(src, dst):
    for name in os.listdir(src):
        if name in PRESERVE_NAMES:
            continue
        s_path = os.path.join(src, name)
        d_path = os.path.join(dst, name)
        if os.path.isdir(s_path):
            os.makedirs(d_path, exist_ok=True)
            _copy_tree(s_path, d_path)
        else:
            shutil.copy2(s_path, d_path)


def apply_update(download_url):
    tmp_dir = tempfile.mkdtemp(prefix="startdeck_upd_")
    zip_path = os.path.join(tmp_dir, "update.zip")
    ext_dir = os.path.join(tmp_dir, "extracted")
    try:
        req = urllib.request.Request(
            download_url,
            headers={"User-Agent": f"StartDeck/{VERSION}"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as f:
            shutil.copyfileobj(resp, f)

        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(ext_dir)

        entries = os.listdir(ext_dir)
        src_root = ext_dir
        if len(entries) == 1 and os.path.isdir(os.path.join(ext_dir, entries[0])):
            candidate = os.path.join(ext_dir, entries[0])
            if os.path.exists(os.path.join(candidate, "StartDeck.exe")) or os.path.exists(os.path.join(candidate, "deck.py")):
                src_root = candidate

        if getattr(sys, "frozen", False):
            # In frozen StartDeck.exe mode, hand off replacement to a detached temp PowerShell script
            ps1_path = os.path.join(tmp_dir, "finish_update.ps1")
            src_esc = src_root.replace("'", "''")
            dst_esc = SCRIPT_DIR.replace("'", "''")
            tmp_esc = tmp_dir.replace("'", "''")
            ps1 = (
                "$ErrorActionPreference = 'Continue'\n"
                f"$src = '{src_esc}'\n"
                f"$dst = '{dst_esc}'\n"
                "$log = Join-Path $dst 'update.log'\n"
                "Add-Content -LiteralPath $log -Value ('[' + (Get-Date -Format 's') + '] Applying update from ' + $src + ' to ' + $dst)\n"
                "Get-Process StartDeck,sensor_helper,audio_helper -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue\n"
                "for ($i = 0; $i -lt 20; $i++) {\n"
                "  $alive = Get-Process StartDeck,sensor_helper,audio_helper -ErrorAction SilentlyContinue\n"
                "  if (-not $alive) { break }\n"
                "  Start-Sleep -Milliseconds 500\n"
                "}\n"
                "Start-Sleep -Milliseconds 500\n"
                "$rc = 0\n"
                "& robocopy $src $dst /E /IS /IT /R:5 /W:1 /NP /NFL /NDL /XF deck_config.json deck_usage.json deck_apps.json update.log /XD icon_cache | Out-Null\n"
                "$rc = $LASTEXITCODE\n"
                "Add-Content -LiteralPath $log -Value ('[' + (Get-Date -Format 's') + '] robocopy exit=' + $rc)\n"
                "$exe = Join-Path $dst 'StartDeck.exe'\n"
                "if (Test-Path $exe) { Start-Process -FilePath $exe -WorkingDirectory $dst }\n"
                f"Start-Sleep -Seconds 2; Remove-Item -LiteralPath '{tmp_esc}' -Recurse -Force -ErrorAction SilentlyContinue\n"
            )
            with open(ps1_path, "w", encoding="utf-8") as f:
                f.write(ps1)
            flags = subprocess.CREATE_NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0)
            subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1_path],
                creationflags=flags,
                close_fds=True,
            )
            return

        _stop_running_deck()
        _copy_tree(src_root, SCRIPT_DIR)

        bat = os.path.join(SCRIPT_DIR, "Start Deck Tray.bat")
        if os.path.exists(bat):
            subprocess.Popen(
                ["cmd.exe", "/c", bat],
                cwd=SCRIPT_DIR,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
    finally:
        if not getattr(sys, "frozen", False):
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--apply":
        apply_update(sys.argv[2])
    else:
        print(json.dumps(check_for_update(), indent=2))
