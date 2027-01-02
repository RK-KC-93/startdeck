import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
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


def _check_via_atom(repo, current_version, channel):
    """Fetch GitHub releases.atom (no REST API rate limit) and filter by channel."""
    atom_url = f"https://github.com/{repo}/releases.atom"
    req = urllib.request.Request(
        atom_url,
        headers={"User-Agent": f"StartDeck/{current_version}"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        xml_bytes = resp.read()
    root = ET.fromstring(xml_bytes)
    ns = "{http://www.w3.org/2005/Atom}"
    want_pre = (channel == "prerelease")
    candidates = []
    for entry in root.findall(f"{ns}entry"):
        id_el = entry.find(f"{ns}id")
        title_el = entry.find(f"{ns}title")
        link_el = entry.find(f"{ns}link")
        if id_el is None or not id_el.text:
            continue
        raw_tag = id_el.text.strip().rsplit("/", 1)[-1]
        if not raw_tag:
            continue
        title = (title_el.text or "").strip() if title_el is not None else raw_tag
        t_low = title.lower()
        is_pre = ("staging" in t_low or "pre" in t_low)
        if is_pre != want_pre:
            continue
        rel_url = link_el.attrib.get("href", "") if link_el is not None else ""
        candidates.append((parse_version(raw_tag), raw_tag, title, rel_url))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    _, raw_tag, title, rel_url = candidates[0]
    latest_ver = raw_tag.lstrip("vV")
    has_update = parse_version(latest_ver) > parse_version(current_version)
    q_tag = urllib.parse.quote(raw_tag, safe="")
    download_url = f"https://github.com/{repo}/releases/download/{q_tag}/StartDeck-{q_tag}-win64.zip"
    return {
        "ok": True,
        "current": current_version,
        "latest": latest_ver or current_version,
        "channel": channel,
        "has_update": has_update,
        "release_url": rel_url or f"https://github.com/{repo}/releases/tag/{q_tag}",
        "notes": title,
        "download_url": download_url,
    }


def check_for_update(repo=GITHUB_REPO, current_version=VERSION, channel=CHANNEL):
    """Query GitHub Releases (Atom feed primary to avoid API rate limits, REST fallback)."""
    try:
        atom_res = _check_via_atom(repo, current_version, channel)
        if atom_res is not None:
            return atom_res
    except Exception:
        pass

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
        if e.code in (403, 429):
            return {"ok": False, "error": f"GitHub API rate limit (HTTP {e.code}). Try again in a few minutes."}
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


def _build_winforms_updater_ps1(download_url, dst_dir, tmp_dir):
    url_esc = download_url.replace("'", "''")
    dst_esc = dst_dir.replace("'", "''")
    tmp_esc = tmp_dir.replace("'", "''")
    ver_esc = VERSION.replace("'", "''")
    return (
        "$ErrorActionPreference = 'Stop'\n"
        "Add-Type -AssemblyName System.Windows.Forms\n"
        "Add-Type -AssemblyName System.Drawing\n"
        "Add-Type -AssemblyName System.IO.Compression.FileSystem\n"
        "[System.Windows.Forms.Application]::EnableVisualStyles()\n"
        f"$url = '{url_esc}'\n"
        f"$dst = '{dst_esc}'\n"
        f"$tmp = '{tmp_esc}'\n"
        f"$ver = '{ver_esc}'\n"
        "$zip = Join-Path $tmp 'update.zip'\n"
        "$ext = Join-Path $tmp 'extracted'\n"
        "$log = Join-Path $dst 'update.log'\n"
        "function Write-Log($msg) {\n"
        "  try { Add-Content -LiteralPath $log -Value ('[' + (Get-Date -Format 's') + '] ' + $msg) } catch {}\n"
        "}\n"
        "Write-Log ('Updater started: ' + $url + ' -> ' + $dst)\n"
        "$form = New-Object System.Windows.Forms.Form\n"
        "$form.Text = 'StartDeck Updater'\n"
        "$form.ClientSize = New-Object System.Drawing.Size(460, 200)\n"
        "$form.StartPosition = 'CenterScreen'\n"
        "$form.FormBorderStyle = 'FixedDialog'\n"
        "$form.MaximizeBox = $false\n"
        "$form.MinimizeBox = $false\n"
        "$form.TopMost = $true\n"
        "$form.BackColor = [System.Drawing.Color]::FromArgb(15, 23, 42)\n"
        "$form.ForeColor = [System.Drawing.Color]::FromArgb(241, 245, 249)\n"
        "$lblTitle = New-Object System.Windows.Forms.Label\n"
        "$lblTitle.Text = 'Updating StartDeck'\n"
        "$lblTitle.Font = New-Object System.Drawing.Font('Segoe UI', 12, [System.Drawing.FontStyle]::Bold)\n"
        "$lblTitle.Location = New-Object System.Drawing.Point(18, 16)\n"
        "$lblTitle.Size = New-Object System.Drawing.Size(424, 24)\n"
        "$form.Controls.Add($lblTitle)\n"
        "$lblPath = New-Object System.Windows.Forms.Label\n"
        "$lblPath.Text = 'Folder: ' + $dst\n"
        "$lblPath.Font = New-Object System.Drawing.Font('Segoe UI', 8.5)\n"
        "$lblPath.ForeColor = [System.Drawing.Color]::FromArgb(148, 163, 184)\n"
        "$lblPath.Location = New-Object System.Drawing.Point(18, 42)\n"
        "$lblPath.Size = New-Object System.Drawing.Size(424, 18)\n"
        "$lblPath.AutoEllipsis = $true\n"
        "$form.Controls.Add($lblPath)\n"
        "$lblStatus = New-Object System.Windows.Forms.Label\n"
        "$lblStatus.Text = 'Connecting to GitHub...'\n"
        "$lblStatus.Font = New-Object System.Drawing.Font('Segoe UI', 9.5)\n"
        "$lblStatus.Location = New-Object System.Drawing.Point(18, 72)\n"
        "$lblStatus.Size = New-Object System.Drawing.Size(424, 22)\n"
        "$form.Controls.Add($lblStatus)\n"
        "$bar = New-Object System.Windows.Forms.ProgressBar\n"
        "$bar.Minimum = 0\n"
        "$bar.Maximum = 100\n"
        "$bar.Value = 2\n"
        "$bar.Style = 'Continuous'\n"
        "$bar.Location = New-Object System.Drawing.Point(18, 102)\n"
        "$bar.Size = New-Object System.Drawing.Size(424, 22)\n"
        "$form.Controls.Add($bar)\n"
        "$btnStart = New-Object System.Windows.Forms.Button\n"
        "$btnStart.Text = 'Start StartDeck Now'\n"
        "$btnStart.Font = New-Object System.Drawing.Font('Segoe UI', 9.5, [System.Drawing.FontStyle]::Bold)\n"
        "$btnStart.BackColor = [System.Drawing.Color]::FromArgb(99, 102, 241)\n"
        "$btnStart.ForeColor = [System.Drawing.Color]::White\n"
        "$btnStart.FlatStyle = 'Flat'\n"
        "$btnStart.Location = New-Object System.Drawing.Point(198, 144)\n"
        "$btnStart.Size = New-Object System.Drawing.Size(156, 36)\n"
        "$btnStart.Visible = $false\n"
        "$form.Controls.Add($btnStart)\n"
        "$btnClose = New-Object System.Windows.Forms.Button\n"
        "$btnClose.Text = 'Close'\n"
        "$btnClose.Font = New-Object System.Drawing.Font('Segoe UI', 9.5)\n"
        "$btnClose.BackColor = [System.Drawing.Color]::FromArgb(30, 41, 59)\n"
        "$btnClose.ForeColor = [System.Drawing.Color]::FromArgb(226, 232, 240)\n"
        "$btnClose.FlatStyle = 'Flat'\n"
        "$btnClose.Location = New-Object System.Drawing.Point(362, 144)\n"
        "$btnClose.Size = New-Object System.Drawing.Size(80, 36)\n"
        "$btnClose.Enabled = $false\n"
        "$form.Controls.Add($btnClose)\n"
        "$btnClose.Add_Click({\n"
        "  try { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue } catch {}\n"
        "  $form.Close()\n"
        "})\n"
        "$btnStart.Add_Click({\n"
        "  $exe = Join-Path $dst 'StartDeck.exe'\n"
        "  if (Test-Path $exe) { Start-Process -FilePath $exe -WorkingDirectory $dst }\n"
        "  try { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue } catch {}\n"
        "  $form.Close()\n"
        "})\n"
        "$script:phase = 'start'\n"
        "$script:wc = $null\n"
        "$script:dlDone = $false\n"
        "$script:dlErr = $null\n"
        "$script:dlPct = 0\n"
        "$script:dlText = ''\n"
        "$timer = New-Object System.Windows.Forms.Timer\n"
        "$timer.Interval = 120\n"
        "function Set-Failed($msg) {\n"
        "  $timer.Stop()\n"
        "  $lblStatus.Text = $msg\n"
        "  $lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(248, 113, 113)\n"
        "  $btnClose.Enabled = $true\n"
        "  Write-Log ('FAILED: ' + $msg)\n"
        "}\n"
        "$timer.Add_Tick({\n"
        "  if ($script:phase -eq 'start') {\n"
        "    $script:phase = 'downloading'\n"
        "    try {\n"
        "      [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12\n"
        "      $script:wc = New-Object System.Net.WebClient\n"
        "      $script:wc.Headers.Add('User-Agent', 'StartDeck/' + $ver)\n"
        "      $script:wc.add_DownloadProgressChanged({\n"
        "        param($s, $e)\n"
        "        $mbR = [math]::Round($e.BytesReceived / 1MB, 1)\n"
        "        if ($e.TotalBytesToReceive -gt 0) {\n"
        "          $mbT = [math]::Round($e.TotalBytesToReceive / 1MB, 1)\n"
        "          $p = $e.ProgressPercentage\n"
        "          $script:dlPct = [int]([math]::Min(75, [math]::Max(2, ($p * 0.75))))\n"
        "          $script:dlText = ('Downloading... ' + $mbR + ' / ' + $mbT + ' MB (' + $p + '%)')\n"
        "        } else {\n"
        "          $script:dlPct = 35\n"
        "          $script:dlText = ('Downloading... ' + $mbR + ' MB')\n"
        "        }\n"
        "      })\n"
        "      $script:wc.add_DownloadFileCompleted({\n"
        "        param($s, $e)\n"
        "        if ($e.Error) { $script:dlErr = $e.Error.Message }\n"
        "        $script:dlDone = $true\n"
        "      })\n"
        "      $script:wc.DownloadFileAsync([Uri]$url, $zip)\n"
        "    } catch {\n"
        "      Set-Failed ('Download error: ' + $_.Exception.Message)\n"
        "    }\n"
        "    return\n"
        "  }\n"
        "  if ($script:phase -eq 'downloading') {\n"
        "    if ($script:dlText) { $lblStatus.Text = $script:dlText }\n"
        "    if ($script:dlPct -gt $bar.Value) { $bar.Value = $script:dlPct }\n"
        "    if ($script:dlDone) {\n"
        "      if ($script:dlErr) { Set-Failed ('Download failed: ' + $script:dlErr); return }\n"
        "      $script:phase = 'extracting'\n"
        "      $bar.Value = 78\n"
        "      $lblStatus.Text = 'Extracting package...'\n"
        "    }\n"
        "    return\n"
        "  }\n"
        "  if ($script:phase -eq 'extracting') {\n"
        "    $script:phase = 'installing'\n"
        "    try {\n"
        "      if (Test-Path $ext) { Remove-Item -LiteralPath $ext -Recurse -Force }\n"
        "      [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $ext)\n"
        "      $src = $ext\n"
        "      $dirs = @(Get-ChildItem -LiteralPath $ext -Directory)\n"
        "      $files = @(Get-ChildItem -LiteralPath $ext -File)\n"
        "      if ($dirs.Count -eq 1 -and $files.Count -eq 0) {\n"
        "        $cand = $dirs[0].FullName\n"
        "        if ((Test-Path (Join-Path $cand 'StartDeck.exe')) -or (Test-Path (Join-Path $cand 'deck.py'))) { $src = $cand }\n"
        "      }\n"
        "      $bar.Value = 85\n"
        "      $lblStatus.Text = 'Stopping running StartDeck...'\n"
        "      [System.Windows.Forms.Application]::DoEvents()\n"
        "      Get-Process StartDeck,sensor_helper,audio_helper -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue\n"
        "      for ($i = 0; $i -lt 20; $i++) {\n"
        "        $alive = Get-Process StartDeck,sensor_helper,audio_helper -ErrorAction SilentlyContinue\n"
        "        if (-not $alive) { break }\n"
        "        Start-Sleep -Milliseconds 500\n"
        "        [System.Windows.Forms.Application]::DoEvents()\n"
        "      }\n"
        "      Start-Sleep -Milliseconds 400\n"
        "      $bar.Value = 92\n"
        "      $lblStatus.Text = 'Installing updated files...'\n"
        "      [System.Windows.Forms.Application]::DoEvents()\n"
        "      & robocopy $src $dst /E /IS /IT /R:5 /W:1 /NP /NFL /NDL /XF deck_config.json deck_usage.json deck_apps.json update.log /XD icon_cache | Out-Null\n"
        "      $rc = $LASTEXITCODE\n"
        "      Write-Log ('robocopy exit=' + $rc)\n"
        "      if ($rc -ge 8) { Set-Failed ('Install failed (robocopy exit ' + $rc + ')'); return }\n"
        "      $bar.Value = 100\n"
        "      $lblStatus.Text = 'Update installed! Click Start StartDeck Now to launch.'\n"
        "      $lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(74, 222, 128)\n"
        "      $btnStart.Visible = $true\n"
        "      $btnClose.Enabled = $true\n"
        "      $form.AcceptButton = $btnStart\n"
        "      $btnStart.Focus()\n"
        "      $timer.Stop()\n"
        "      $script:phase = 'done'\n"
        "    } catch {\n"
        "      Set-Failed ('Install error: ' + $_.Exception.Message)\n"
        "    }\n"
        "  }\n"
        "})\n"
        "$form.Add_Shown({ $timer.Start() })\n"
        "[void]$form.ShowDialog()\n"
    )


def apply_update(download_url):
    tmp_dir = tempfile.mkdtemp(prefix="startdeck_upd_")
    if getattr(sys, "frozen", False) and os.name == "nt":
        ps1_path = os.path.join(tmp_dir, "startdeck_updater.ps1")
        with open(ps1_path, "w", encoding="utf-8") as f:
            f.write(_build_winforms_updater_ps1(download_url, SCRIPT_DIR, tmp_dir))
        flags = subprocess.CREATE_NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen(
            ["powershell.exe", "-STA", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", ps1_path],
            creationflags=flags,
            close_fds=True,
        )
        return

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
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--apply":
        apply_update(sys.argv[2])
    else:
        print(json.dumps(check_for_update(), indent=2))
