import asyncio
import atexit
import codecs
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import io
import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

from editor_ui import EDITOR_HTML
import updater
from version import CHANNEL, VERSION, apk_version_code

BOOT_ID = str(int(time.time()))

# Network security: allow localhost by default (plus LAN/allowed_ips from config)
ALLOWED_IPS = {"127.0.0.1", "::1"}

# Try localhost first, fall back to LAN IP
LHM_URLS = [
    "http://127.0.0.1:8085/data.json",
    "http://192.168.0.184:8085/data.json",
]

MEDIA_OK = False
try:
    from winsdk.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as MediaManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
    )
    from winsdk.windows.storage.streams import DataReader
    MEDIA_OK = True
except Exception:
    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as MediaManager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
        )
        from winrt.windows.storage.streams import DataReader
        MEDIA_OK = True
    except Exception:
        pass

KEYS = {
    "prev": 0xB1,
    "play_pause": 0xB3,
    "next": 0xB0,
    "vol_down": 0xAE,
    "mute": 0xAD,
    "vol_up": 0xAF,
}

# Virtual key codes for combos
VK_LWIN = 0x5B
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_ESCAPE = 0x1B
VK_F10 = 0x79
VK_D = 0x44
VK_F = 0x46
VK_G = 0x47
VK_M = 0x4D
VK_P = 0x50
VK_R = 0x52
VK_S = 0x53
VK_Z = 0x5A
VK_OEM_3 = 0xC0

HOTKEYS = {
    "snip": [VK_LWIN, VK_SHIFT, VK_S],
    "clip": [VK_MENU, VK_F10],
    "discord_mute": [VK_CONTROL, VK_SHIFT, VK_M],
    "discord_deafen": [VK_CONTROL, VK_SHIFT, VK_D],
    "game_bar": [VK_LWIN, VK_G],
    "task_mgr": [VK_CONTROL, VK_SHIFT, VK_ESCAPE],
    "show_desktop": [VK_LWIN, VK_D],
    "cmd_palette": [VK_CONTROL, VK_SHIFT, VK_P],
    "toggle_term": [VK_CONTROL, VK_OEM_3],
    "format_doc": [VK_SHIFT, VK_MENU, VK_F],
    "nv_overlay": [VK_MENU, VK_Z],
    "perf_overlay": [VK_MENU, VK_R],
}

APPS = {
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "arke": r"explorer.exe",
    "terminal": r"wt.exe",
    "discord": os.path.expandvars(r"%LOCALAPPDATA%\Discord\Update.exe"),
    "vscode": "code",
    "antigravity": "antigravity",
}

APP_PROCS = {
    "chrome": {"chrome.exe"},
    "arke": {"explorer.exe"},
    "terminal": {"windowsterminal.exe", "wt.exe"},
    "discord": {"discord.exe"},
    "vscode": {"code.exe"},
    "antigravity": {"antigravity.exe"},
}

APP_LABELS = {
    "chrome": "Chrome",
    "arke": "Arke Files",
    "terminal": "Terminal",
    "discord": "Discord",
    "vscode": "VS Code",
    "antigravity": "Antigravity",
}

SCRIPT_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
SLOTS_FILE = os.path.join(SCRIPT_DIR, "deck_apps.json")
CONFIG_FILE = os.path.join(SCRIPT_DIR, "deck_config.json")
USAGE_FILE = os.path.join(SCRIPT_DIR, "deck_usage.json")
ICON_DIR = os.path.join(SCRIPT_DIR, "icon_cache")

CONFIG_LOCK = threading.Lock()
CONFIG = {}
CONFIG_REV = 1
USAGE_LOCK = threading.Lock()
APP_USAGE = {}


def _load_usage():
    global APP_USAGE
    if os.path.exists(USAGE_FILE):
        try:
            with open(USAGE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                APP_USAGE = {str(k).lower(): int(v) for k, v in data.items() if isinstance(v, (int, float))}
                return
        except Exception:
            pass
    APP_USAGE = {}


def _record_app_usage(target, proc_name=""):
    keys = set()
    if proc_name:
        keys.add(proc_name.lower())
    if target:
        base = os.path.basename(target).lower()
        if base:
            keys.add(base)
    if not keys:
        return
    with USAGE_LOCK:
        for k in keys:
            APP_USAGE[k] = APP_USAGE.get(k, 0) + 1
        try:
            tmp = USAGE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(APP_USAGE, f, indent=2)
            os.replace(tmp, USAGE_FILE)
        except Exception:
            pass


def _get_running_procs():
    procs = set()
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindowTextLengthW(hwnd) <= 0:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if hproc:
            try:
                buf = ctypes.create_unicode_buffer(512)
                size = wintypes.DWORD(512)
                if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                    procs.add(os.path.basename(buf.value).lower())
            finally:
                kernel32.CloseHandle(hproc)
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(callback), 0)
    except Exception:
        pass
    return procs


def _get_userassist_counts():
    counts = {}
    guids = (
        "{CEBFF5CD-ACE2-4F4F-9178-9926F41749EA}",
        "{F4E57C4B-2036-45F0-A9AB-443BCFE33D9F}",
    )
    for g in guids:
        path = rf"Software\Microsoft\Windows\CurrentVersion\Explorer\UserAssist\{g}\Count"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                i = 0
                while True:
                    try:
                        name, val, _ = winreg.EnumValue(k, i)
                        i += 1
                        if isinstance(val, bytes) and len(val) >= 8:
                            cnt = struct.unpack_from("<I", val, 4)[0]
                            if cnt <= 0:
                                continue
                            dec = codecs.decode(name, "rot_13")
                            base = os.path.basename(dec).lower()
                            if not base or base == "ueme_ctlsession":
                                continue
                            if cnt > counts.get(base, 0):
                                counts[base] = cnt
                            if base.endswith(".lnk"):
                                stem = base[:-4]
                                if cnt > counts.get(stem, 0):
                                    counts[stem] = cnt
                    except OSError:
                        break
        except OSError:
            pass
    return counts


def _get_taskbar_pinned():
    tb = os.path.expandvars(r"%APPDATA%\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar")
    pinned = set()
    try:
        if os.path.isdir(tb):
            for f in os.listdir(tb):
                if f.lower().endswith(".lnk"):
                    pinned.add(f[:-4].lower())
    except Exception:
        pass
    return pinned


def _rank_installed_apps(apps):
    ua_counts = _get_userassist_counts()
    pinned = _get_taskbar_pinned()
    running = _get_running_procs()
    with USAGE_LOCK:
        usage_copy = dict(APP_USAGE)

    ranked = []
    for entry in apps:
        item = dict(entry)
        lbl_low = (item.get("label") or "").strip().lower()
        proc_low = (item.get("proc") or "").strip().lower()
        tgt_base = os.path.basename(item.get("target") or "").lower()

        deck_cnt = max(usage_copy.get(proc_low, 0), usage_copy.get(tgt_base, 0))
        ua = max(ua_counts.get(proc_low, 0), ua_counts.get(tgt_base, 0), ua_counts.get(lbl_low, 0))
        is_pinned = (lbl_low in pinned) or ("chrome" in lbl_low and "google chrome" in pinned) or (lbl_low == "explorer" and "file explorer" in pinned)
        is_running = bool(proc_low and proc_low in running and proc_low != "explorer.exe")

        score = deck_cnt * 25 + ua * 10 + (100 if is_pinned else 0) + (40 if is_running else 0)
        if is_running:
            badge = "Running"
        elif is_pinned:
            badge = "Pinned"
        elif ua >= 3 or deck_cnt >= 2:
            badge = "Popular"
        else:
            badge = ""

        item["score"] = score
        item["badge"] = badge
        ranked.append(item)

    ranked.sort(key=lambda x: (-x["score"], (x.get("label") or "").lower()))
    return ranked


def _browse_exe_dialog():
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$f = New-Object System.Windows.Forms.Form;"
        "$f.TopMost = $true; $f.StartPosition = 'CenterScreen'; $f.Size = New-Object System.Drawing.Size(1,1); $f.ShowInTaskbar = $false;"
        "$dlg = New-Object System.Windows.Forms.OpenFileDialog;"
        "$dlg.Title = 'Select Application (.exe)';"
        "$dlg.Filter = 'Applications (*.exe;*.bat;*.cmd;*.lnk)|*.exe;*.bat;*.cmd;*.lnk|All Files (*.*)|*.*';"
        "$res = $dlg.ShowDialog($f);"
        "$f.Dispose();"
        "if ($res -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.FileName }"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", ps],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=120,
            check=False,
        )
        chosen = (res.stdout or "").strip().splitlines()
        path = chosen[-1].strip() if chosen else ""
    except Exception as e:
        return {"ok": False, "error": str(e)}

    if not path or not os.path.exists(path):
        return {"ok": False, "cancelled": True}

    target = path
    args = ""
    if path.lower().endswith(".lnk"):
        ps_lnk = (
            "$ErrorActionPreference='SilentlyContinue';"
            "$sh = New-Object -ComObject WScript.Shell;"
            f"$sc = $sh.CreateShortcut('{path.replace(chr(39), chr(39)*2)}');"
            "Write-Output ($sc.TargetPath + \"`n\" + $sc.Arguments)"
        )
        try:
            r2 = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_lnk],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                timeout=10,
                check=False,
            )
            lines = (r2.stdout or "").splitlines()
            if lines and lines[0].strip():
                target = lines[0].strip()
                args = lines[1].strip() if len(lines) > 1 else ""
        except Exception:
            pass

    base = os.path.basename(target)
    proc = base.lower() if base.lower().endswith(".exe") else ""
    stem = os.path.splitext(os.path.basename(path))[0]
    label = stem.replace("_", " ").strip() or base
    iid, has_ico, color = _ensure_icon_for_target(target, label)
    return {
        "ok": True,
        "target": target,
        "args": args,
        "proc": proc,
        "label": label,
        "icon_id": iid,
        "has_icon": has_ico,
        "color": color,
    }


def _get_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


PC_HOST = socket.gethostname()


def _get_lan_mac(lan_ip=None):
    target_ip = lan_ip or _get_lan_ip()
    try:
        out = subprocess.check_output(
            ["ipconfig", "/all"],
            text=True,
            errors="ignore",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=5,
        )
        cur_mac = ""
        for line in out.splitlines():
            m = re.search(r"Physical Address[\s.]*:\s*([0-9A-Fa-f-]{17})", line)
            if m:
                cur_mac = m.group(1).replace("-", ":").upper()
            elif target_ip and target_ip in line and cur_mac:
                return cur_mac
            elif line.strip() == "":
                cur_mac = ""
    except Exception:
        pass
    node = uuid.getnode()
    if (node >> 40) % 2 == 0:
        return ":".join(f"{(node >> ele) & 0xff:02X}" for ele in range(40, -1, -8))
    return ""


PC_MAC = _get_lan_mac()


def _apk_path():
    for p in (
        os.path.join(SCRIPT_DIR, "libs", "StartDeck.apk"),
        os.path.join(SCRIPT_DIR, "StartDeck.apk"),
    ):
        if os.path.isfile(p):
            return p
    return ""


def _udp_beacon_loop():
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("0.0.0.0", 8081))
        sock.settimeout(2.5)
    except Exception as e:
        print("UDP beacon unavailable:", e)
        if sock:
            try:
                sock.close()
            except Exception:
                pass
        return
    while True:
        payload = json.dumps({
            "app": "StartDeck",
            "host": PC_HOST,
            "ip": _get_lan_ip(),
            "port": 8080,
            "mac": PC_MAC,
        }).encode("utf-8")
        try:
            data, addr = sock.recvfrom(256)
            if b"STARTDECK_DISCOVER" in data:
                sock.sendto(payload, addr)
        except socket.timeout:
            try:
                sock.sendto(payload, ("255.255.255.255", 8081))
            except Exception:
                pass
        except Exception:
            time.sleep(1.0)


def _parse_hotkey_str(expr):
    if not expr:
        return []
    key_map = {
        "ctrl": VK_CONTROL, "control": VK_CONTROL,
        "alt": VK_MENU, "menu": VK_MENU,
        "shift": VK_SHIFT,
        "win": VK_LWIN, "lwin": VK_LWIN,
        "esc": VK_ESCAPE, "escape": VK_ESCAPE,
        "space": 0x20, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
        "`": VK_OEM_3, "~": VK_OEM_3,
    }
    for i in range(1, 13):
        key_map[f"f{i}"] = 0x6F + i
    vks = []
    for part in str(expr).split("+"):
        p = part.strip().lower()
        if not p:
            continue
        if p in key_map:
            vks.append(key_map[p])
        elif len(p) == 1 and ("a" <= p <= "z" or "0" <= p <= "9"):
            vks.append(ord(p.upper()))
    return vks


def _ensure_icon_for_target(target, label=""):
    if not target:
        return "", False, "#6366f1"
    resolved = target if ("\\" in target or "/" in target) else (shutil.which(target) or "")
    if not resolved or not os.path.exists(resolved):
        return "", False, "#6366f1"
    iid = "cust_" + hashlib.md5(resolved.lower().encode("utf-8")).hexdigest()[:10]
    png_path = os.path.join(ICON_DIR, f"{iid}.png")
    if not os.path.exists(png_path):
        _extract_icons_ps([{"src": resolved, "png": png_path}])
    if os.path.exists(png_path):
        return iid, True, _compute_icon_accent(png_path, "#6366f1")
    return "", False, "#6366f1"


def default_config():
    return {
        "allowed_ips": ["127.0.0.1"],
        "allow_lan": True,
        "auto_update": True,
        "spacing": 8,
        "radius": 16,
        "wave_bg": True,
        "screensaver": {
            "style": "digital",
            "hour24": True,
            "show_seconds": False,
            "show_widgets": True,
            "show_player": True,
            "show_clock_tab": True,
        },
        "tabs": [
            {
                "id": "home",
                "name": "Home",
                "kind": "deck",
                "cols": 3,
                "rows": 0,
                "show_stats": True,
                "show_now_playing": True,
                "stats_flex": 1,
                "nowplay_flex": 1,
                "row_flex": [],
                "tiles": [
                    {"id": "t_h0", "type": "key", "cmd": "vol_down", "label": "Vol Down", "color": "#2d3748", "icon": "vol_down", "confirm": False},
                    {"id": "t_h1", "type": "key", "cmd": "mute", "label": "Mute", "color": "#f87171", "icon": "mute", "confirm": False},
                    {"id": "t_h2", "type": "key", "cmd": "vol_up", "label": "Vol Up", "color": "#4ade80", "icon": "vol_up", "confirm": False},
                    {"id": "slot_0", "type": "app", "label": "Chrome", "target": APPS["chrome"], "args": "", "proc": "chrome.exe", "color": "#facc15", "icon_id": "builtin_chrome", "has_icon": False, "confirm": False},
                    {"id": "slot_1", "type": "app", "label": "Arke Files", "target": APPS["arke"], "args": "", "proc": "explorer.exe", "color": "#fbbf24", "icon_id": "builtin_arke", "has_icon": False, "confirm": False},
                    {"id": "slot_2", "type": "app", "label": "Notepad", "target": "notepad.exe", "args": "", "proc": "notepad.exe", "color": "#38bdf8", "icon_id": "builtin_notepad", "has_icon": False, "confirm": False},
                    {"id": "slot_3", "type": "app", "label": "Calculator", "target": "calc.exe", "args": "", "proc": "calculatorapp.exe", "color": "#94a3b8", "icon_id": "builtin_calc", "has_icon": False, "confirm": False},
                    {"id": "slot_4", "type": "app", "label": "Paint", "target": "mspaint.exe", "args": "", "proc": "mspaint.exe", "color": "#f472b6", "icon_id": "builtin_paint", "has_icon": False, "confirm": False},
                    {"id": "slot_5", "type": "app", "label": "Explorer", "target": "explorer.exe", "args": "", "proc": "explorer.exe", "color": "#fbbf24", "icon_id": "builtin_arke", "has_icon": False, "confirm": False},
                ],
            },
            {
                "id": "coding",
                "name": "Coding",
                "kind": "deck",
                "cols": 3,
                "rows": 0,
                "show_stats": True,
                "show_now_playing": False,
                "stats_flex": 1,
                "nowplay_flex": 1,
                "row_flex": [],
                "tiles": [
                    {"id": "code_0", "type": "app", "label": "VS Code", "target": APPS["vscode"], "args": "", "proc": "code.exe", "color": "#60a5fa", "icon_id": "builtin_vscode", "has_icon": False, "confirm": False},
                    {"id": "code_1", "type": "app", "label": "Antigravity", "target": APPS["antigravity"], "args": "", "proc": "antigravity.exe", "color": "#c084fc", "icon_id": "builtin_antigravity", "has_icon": False, "confirm": False},
                    {"id": "code_2", "type": "app", "label": "Terminal", "target": APPS["terminal"], "args": "", "proc": "windowsterminal.exe", "color": "#4ade80", "icon_id": "builtin_terminal", "has_icon": False, "confirm": False},
                    {"id": "t_c3", "type": "scene", "tab_id": "coding", "label": "Coding Mode", "color": "#38bdf8", "icon": "scene", "confirm": False},
                    {"id": "t_c4", "type": "pomo", "label": "Pomodoro Start", "color": "#fbbf24", "icon": "pomo", "confirm": False},
                    {"id": "t_c5", "type": "pomo_reset", "label": "Reset Timer", "color": "#fbbf24", "icon": "reload", "confirm": False},
                    {"id": "t_c6", "type": "hotkey", "cmd": "cmd_palette", "label": "Cmd Palette", "color": "#a78bfa", "icon": "cmd_palette", "confirm": False},
                    {"id": "t_c7", "type": "hotkey", "cmd": "toggle_term", "label": "Toggle Term", "color": "#4ade80", "icon": "toggle_term", "confirm": False},
                    {"id": "t_c8", "type": "hotkey", "cmd": "format_doc", "label": "Format Doc", "color": "#38bdf8", "icon": "format_doc", "confirm": False},
                ],
            },
            {
                "id": "gaming",
                "name": "Gaming",
                "kind": "deck",
                "cols": 3,
                "rows": 0,
                "show_stats": True,
                "show_now_playing": False,
                "stats_flex": 1,
                "nowplay_flex": 1,
                "row_flex": [],
                "tiles": [
                    {"id": "game_0", "type": "app", "label": "Discord", "target": APPS["discord"], "args": "--processStart Discord.exe", "proc": "discord.exe", "color": "#818cf8", "icon_id": "builtin_discord", "has_icon": False, "confirm": False},
                    {"id": "game_1", "type": "app", "label": "Steam", "target": r"C:\Program Files (x86)\Steam\steam.exe", "args": "", "proc": "steam.exe", "color": "#38bdf8", "icon_id": "builtin_steam", "has_icon": False, "confirm": False},
                    {"id": "game_2", "type": "app", "label": "Riot Client", "target": r"E:\Riot Games\Riot Client\RiotClientServices.exe", "args": "", "proc": "riotclientservices.exe", "color": "#f87171", "icon_id": "builtin_riot", "has_icon": False, "confirm": False},
                    {"id": "t_g3", "type": "hotkey", "cmd": "clip", "label": "Save Clip", "color": "#4ade80", "icon": "clip", "confirm": False},
                    {"id": "t_g4", "type": "hotkey", "cmd": "discord_mute", "label": "Mic Mute", "color": "#fbbf24", "icon": "discord_mute", "confirm": False},
                    {"id": "t_g5", "type": "hotkey", "cmd": "discord_deafen", "label": "Deafen", "color": "#f87171", "icon": "discord_deafen", "confirm": False},
                    {"id": "t_g6", "type": "hotkey", "cmd": "game_bar", "label": "Game Bar", "color": "#38bdf8", "icon": "game_bar", "confirm": False},
                    {"id": "t_g7", "type": "hotkey", "cmd": "nv_overlay", "label": "NV Overlay", "color": "#4ade80", "icon": "nv_overlay", "confirm": False},
                    {"id": "t_g8", "type": "hotkey", "cmd": "perf_overlay", "label": "Perf Overlay", "color": "#fbbf24", "icon": "perf_overlay", "confirm": False},
                ],
            },
            {
                "id": "system",
                "name": "System",
                "kind": "deck",
                "cols": 3,
                "rows": 0,
                "show_stats": True,
                "show_now_playing": False,
                "stats_flex": 1,
                "nowplay_flex": 1,
                "row_flex": [],
                "tiles": [
                    {"id": "t_s0", "type": "system", "cmd": "lock", "label": "Lock PC", "color": "#f87171", "icon": "lock", "confirm": True},
                    {"id": "t_s1", "type": "system", "cmd": "display_off", "label": "Display Off", "color": "#fbbf24", "icon": "display_off", "confirm": True},
                    {"id": "t_s2", "type": "hotkey", "cmd": "snip", "label": "Screenshot", "color": "#38bdf8", "icon": "snip", "confirm": False},
                    {"id": "t_s3", "type": "hotkey", "cmd": "task_mgr", "label": "Task Manager", "color": "#4ade80", "icon": "task_mgr", "confirm": False},
                    {"id": "t_s4", "type": "hotkey", "cmd": "show_desktop", "label": "Show Desktop", "color": "#cbd5e1", "icon": "show_desktop", "confirm": False},
                    {"id": "t_s5", "type": "system", "cmd": "reload", "label": "Reload Deck", "color": "#60a5fa", "icon": "reload", "confirm": False},
                ],
            },
        ],
    }


def _save_config_locked():
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(CONFIG, f, indent=2)
    os.replace(tmp, CONFIG_FILE)


def _sanitize_config(raw):
    d = default_config()
    if not isinstance(raw, dict):
        return d
    ips = [str(x).strip() for x in (raw.get("allowed_ips") or []) if str(x).strip()]
    if "127.0.0.1" not in ips:
        ips.insert(0, "127.0.0.1")
    d["allowed_ips"] = ips
    d["allow_lan"] = bool(raw.get("allow_lan", True))
    d["auto_update"] = bool(raw.get("auto_update", True))
    try:
        d["spacing"] = max(2, min(24, int(raw.get("spacing", 8))))
    except Exception:
        d["spacing"] = 8
    try:
        d["radius"] = max(4, min(28, int(raw.get("radius", 16))))
    except Exception:
        d["radius"] = 16
    d["wave_bg"] = bool(raw.get("wave_bg", True))

    raw_sv = raw.get("screensaver")
    if isinstance(raw_sv, dict):
        d["screensaver"] = {
            "style": "analog" if raw_sv.get("style") == "analog" else "digital",
            "hour24": bool(raw_sv.get("hour24", True)),
            "show_seconds": bool(raw_sv.get("show_seconds", False)),
            "show_widgets": bool(raw_sv.get("show_widgets", True)),
            "show_player": bool(raw_sv.get("show_player", True)),
            "show_clock_tab": bool(raw_sv.get("show_clock_tab", True)),
        }

    tabs = []
    for i, t in enumerate(raw.get("tabs") or []):
        if not isinstance(t, dict):
            continue
        if t.get("kind") == "clock":
            continue
        tid = str(t.get("id") or f"tab_{i}").strip()
        tname = str(t.get("name") or f"Tab {i + 1}").strip()
        kind = "deck"
        try:
            cols = max(2, min(6, int(t.get("cols", 3))))
        except Exception:
            cols = 3
        try:
            rows = max(0, min(6, int(t.get("rows", 0))))
        except Exception:
            rows = 0
        def _clamp_flex(val):
            try:
                return max(1, min(8, int(val)))
            except Exception:
                return 1
        stats_flex = _clamp_flex(t.get("stats_flex", 1))
        nowplay_flex = _clamp_flex(t.get("nowplay_flex", 1))
        row_flex = []
        raw_rf = t.get("row_flex")
        if isinstance(raw_rf, list):
            for rv in raw_rf[:12]:
                row_flex.append(_clamp_flex(rv))
        clean_tiles = []
        for j, tile in enumerate(t.get("tiles") or []):
            if not isinstance(tile, dict):
                continue
            nt = dict(tile)
            nt["id"] = str(nt.get("id") or f"{tid}_{j}")
            nt["type"] = str(nt.get("type") or "spacer")
            nt["label"] = str(nt.get("label") or "")
            nt["color"] = str(nt.get("color") or "#6366f1")
            nt["confirm"] = bool(nt.get("confirm", False))
            if nt["type"] == "app":
                iid = nt.get("icon_id", "")
                if iid and os.path.exists(os.path.join(ICON_DIR, f"{iid}.png")):
                    nt["has_icon"] = True
                elif nt.get("target"):
                    new_iid, ok_ico, new_col = _ensure_icon_for_target(nt["target"], nt["label"])
                    if ok_ico:
                        nt["icon_id"] = new_iid
                        nt["has_icon"] = True
                        if nt["color"] == "#6366f1":
                            nt["color"] = new_col
                    else:
                        nt["has_icon"] = False
                else:
                    nt["has_icon"] = False
            clean_tiles.append(nt)
        tabs.append({
            "id": tid,
            "name": tname,
            "kind": kind,
            "cols": cols,
            "rows": rows,
            "show_stats": bool(t.get("show_stats", kind != "clock")),
            "show_now_playing": bool(t.get("show_now_playing", False)),
            "stats_flex": stats_flex,
            "nowplay_flex": nowplay_flex,
            "row_flex": row_flex,
            "tiles": clean_tiles,
        })
    if tabs:
        home_idx = next((idx for idx, tb in enumerate(tabs) if tb.get("id") == "home"), -1)
        if home_idx > 0:
            tabs.insert(0, tabs.pop(home_idx))
        elif home_idx == -1:
            tabs.insert(0, d["tabs"][0])
        d["tabs"] = tabs
    return d


def load_config():
    global CONFIG
    os.makedirs(ICON_DIR, exist_ok=True)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                CONFIG = _sanitize_config(json.load(f))
            return
        except Exception:
            pass
    cfg = default_config()
    if os.path.exists(SLOTS_FILE):
        try:
            with open(SLOTS_FILE, "r", encoding="utf-8") as f:
                old_slots = json.load(f)
            if isinstance(old_slots, dict):
                for tab in cfg["tabs"]:
                    for tile in tab["tiles"]:
                        if tile["id"] in old_slots and isinstance(old_slots[tile["id"]], dict):
                            s = old_slots[tile["id"]]
                            for k in ("label", "target", "args", "proc", "color", "icon_id", "has_icon"):
                                if k in s:
                                    tile[k] = s[k]
        except Exception:
            pass
    CONFIG = _sanitize_config(cfg)
    _save_config_locked()
SENSOR_HELPER = os.path.join(SCRIPT_DIR, "libs", "sensor_helper.exe")
AUDIO_HELPER = os.path.join(SCRIPT_DIR, "libs", "audio_helper.exe")

DEFAULT_SLOTS = {
    # Home: everyday apps
    "slot_0": {"id": "builtin_chrome", "label": "Chrome", "target": APPS["chrome"], "args": "", "proc": "chrome.exe", "color": "#facc15", "icon_id": "builtin_chrome", "has_icon": False},
    "slot_1": {"id": "builtin_arke", "label": "Arke Files", "target": APPS["arke"], "args": "", "proc": "explorer.exe", "color": "#fbbf24", "icon_id": "builtin_arke", "has_icon": False},
    "slot_2": {"id": "builtin_notepad", "label": "Notepad", "target": "notepad.exe", "args": "", "proc": "notepad.exe", "color": "#38bdf8", "icon_id": "builtin_notepad", "has_icon": False},
    "slot_3": {"id": "builtin_calc", "label": "Calculator", "target": "calc.exe", "args": "", "proc": "calculatorapp.exe", "color": "#94a3b8", "icon_id": "builtin_calc", "has_icon": False},
    "slot_4": {"id": "builtin_paint", "label": "Paint", "target": "mspaint.exe", "args": "", "proc": "mspaint.exe", "color": "#f472b6", "icon_id": "builtin_paint", "has_icon": False},
    "slot_5": {"id": "builtin_explorer", "label": "Explorer", "target": "explorer.exe", "args": "", "proc": "explorer.exe", "color": "#fbbf24", "icon_id": "builtin_arke", "has_icon": False},
    # Coding: dev tools
    "code_0": {"id": "builtin_vscode", "label": "VS Code", "target": APPS["vscode"], "args": "", "proc": "code.exe", "color": "#60a5fa", "icon_id": "builtin_vscode", "has_icon": False},
    "code_1": {"id": "builtin_antigravity", "label": "Antigravity", "target": APPS["antigravity"], "args": "", "proc": "antigravity.exe", "color": "#c084fc", "icon_id": "builtin_antigravity", "has_icon": False},
    "code_2": {"id": "builtin_terminal", "label": "Terminal", "target": APPS["terminal"], "args": "", "proc": "windowsterminal.exe", "color": "#4ade80", "icon_id": "builtin_terminal", "has_icon": False},
    # Gaming: game launchers & comms
    "game_0": {"id": "builtin_discord", "label": "Discord", "target": APPS["discord"], "args": "--processStart Discord.exe", "proc": "discord.exe", "color": "#818cf8", "icon_id": "builtin_discord", "has_icon": False},
    "game_1": {"id": "builtin_steam", "label": "Steam", "target": r"C:\Program Files (x86)\Steam\steam.exe", "args": "", "proc": "steam.exe", "color": "#38bdf8", "icon_id": "builtin_steam", "has_icon": False},
    "game_2": {"id": "builtin_riot", "label": "Riot Client", "target": r"E:\Riot Games\Riot Client\RiotClientServices.exe", "args": "", "proc": "riotclientservices.exe", "color": "#f87171", "icon_id": "builtin_riot", "has_icon": False},
}

APPS_LOCK = threading.Lock()
SLOTS = {}
SLOTS_REV = 1
APP_CATALOG = {}


def _load_slots():
    global SLOTS
    os.makedirs(ICON_DIR, exist_ok=True)
    loaded = {}
    if os.path.exists(SLOTS_FILE):
        try:
            with open(SLOTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                loaded = data
        except Exception:
            loaded = {}
    slots = {}
    for k, default_v in DEFAULT_SLOTS.items():
        v = loaded.get(k)
        if isinstance(v, dict) and v.get("label") and v.get("target") is not None:
            merged = dict(default_v)
            merged.update(v)
            icon_id = merged.get("icon_id", "")
            merged["has_icon"] = bool(icon_id and os.path.exists(os.path.join(ICON_DIR, f"{icon_id}.png")))
            slots[k] = merged
        else:
            slots[k] = dict(default_v)
    SLOTS = slots
    if not os.path.exists(SLOTS_FILE):
        _save_slots_locked()


def _save_slots_locked():
    tmp = SLOTS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(SLOTS, f, indent=2)
    os.replace(tmp, SLOTS_FILE)


def _compute_icon_accent(png_path, fallback="#6366f1"):
    try:
        img = Image.open(png_path).convert("RGBA").resize((24, 24))
        best = None
        best_score = -1.0
        for r, g, b, a in img.getdata():
            if a < 64:
                continue
            mx = max(r, g, b)
            mn = min(r, g, b)
            if mx < 45 or mn > 235:
                continue
            sat = (mx - mn) / float(mx) if mx else 0.0
            score = sat * 2.0 + (mx / 255.0) * 0.5
            if score > best_score:
                best_score = score
                best = (r, g, b)
        if best:
            r, g, b = best
            r = min(255, max(75, int(r * 1.1)))
            g = min(255, max(75, int(g * 1.1)))
            b = min(255, max(75, int(b * 1.1)))
            return "#%02x%02x%02x" % (r, g, b)
    except Exception:
        pass
    return fallback


def _extract_icons_ps(items):
    if not items:
        return
    os.makedirs(ICON_DIR, exist_ok=True)
    ps_items = json.dumps(items)
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "Add-Type -AssemblyName System.Drawing;"
        f"$items = '{ps_items.replace(chr(39), chr(39)*2)}' | ConvertFrom-Json;"
        "foreach ($it in $items) {"
        "  if (Test-Path $it.png) { continue }"
        "  $src = $it.src;"
        "  if (-not $src -or -not (Test-Path $src)) { continue }"
        "  $ic = [System.Drawing.Icon]::ExtractAssociatedIcon($src);"
        "  if ($ic) {"
        "    $bm = $ic.ToBitmap();"
        "    $bm.Save($it.png, [System.Drawing.Imaging.ImageFormat]::Png);"
        "    $bm.Dispose(); $ic.Dispose();"
        "  }"
        "}"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=15,
            check=False,
        )
    except Exception as e:
        print("Icon extract warning:", e)


def _scan_installed_apps():
    global SLOTS_REV
    os.makedirs(ICON_DIR, exist_ok=True)
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$sh = New-Object -ComObject WScript.Shell;"
        "$dirs = @("
        "  (Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'),"
        "  'C:\\ProgramData\\Microsoft\\Windows\\Start Menu\\Programs'"
        ");"
        "$seen = @{}; $out = @();"
        "foreach ($d in $dirs) {"
        "  if (-not (Test-Path $d)) { continue }"
        "  Get-ChildItem -Path $d -Filter '*.lnk' -Recurse | ForEach-Object {"
        "    $name = $_.BaseName;"
        "    if ($name -match 'uninstall|readme|help|license|manual|website|repair|update') { return }"
        "    $sc = $sh.CreateShortcut($_.FullName);"
        "    $tgt = $sc.TargetPath;"
        "    if (-not $tgt -or -not (Test-Path $tgt)) { return }"
        "    $ext = [System.IO.Path]::GetExtension($tgt).ToLower();"
        "    if ($ext -ne '.exe' -and $ext -ne '.bat' -and $ext -ne '.cmd') { return }"
        "    $key = ($name + '|' + $tgt).ToLower();"
        "    if ($seen.ContainsKey($key)) { return }"
        "    $seen[$key] = $true;"
        "    $ico = '';"
        "    if ($sc.IconLocation) { $p = ($sc.IconLocation -split ',')[0].Trim('\" '); if ($p -and (Test-Path $p)) { $ico = $p } }"
        "    if (-not $ico) { $ico = $tgt }"
        "    $out += [PSCustomObject]@{ name=$name; target=$tgt; args=($sc.Arguments + ''); icon_src=$ico };"
        "  }"
        "}"
        "$out | Sort-Object name | ConvertTo-Json -Compress"
    )
    raw_list = []
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=20,
            check=False,
        )
        txt = (res.stdout or "").strip()
        if txt:
            parsed = json.loads(txt)
            if isinstance(parsed, dict):
                raw_list = [parsed]
            elif isinstance(parsed, list):
                raw_list = parsed
    except Exception as e:
        print("App scan warning:", e)

    catalog = {}
    extract_jobs = []
    for item in raw_list:
        name = (item.get("name") or "").strip()
        target = (item.get("target") or "").strip()
        args = (item.get("args") or "").strip()
        icon_src = (item.get("icon_src") or target).strip()
        if not name or not target:
            continue
        app_id = hashlib.md5(f"{name}|{target}".lower().encode("utf-8")).hexdigest()[:12]
        png_path = os.path.join(ICON_DIR, f"{app_id}.png")
        if not os.path.exists(png_path):
            extract_jobs.append({"src": icon_src, "png": png_path})
        proc = os.path.basename(target).lower() if target.lower().endswith(".exe") else ""
        catalog[app_id] = {
            "id": app_id,
            "label": name,
            "target": target,
            "args": args,
            "proc": proc,
            "icon_id": app_id,
            "has_icon": False,
            "color": "#6366f1",
        }

    # Add built-in defaults so they are always available in the picker
    existing_names = {e["label"].lower(): e for e in catalog.values()}
    builtins = [
        ("builtin_chrome", "Chrome", APPS["chrome"], "", "chrome.exe", "#facc15"),
        ("builtin_arke", "Arke Files", APPS["arke"], "", "explorer.exe", "#fbbf24"),
        ("builtin_notepad", "Notepad", "notepad.exe", "", "notepad.exe", "#38bdf8"),
        ("builtin_calc", "Calculator", "calc.exe", "", "calculatorapp.exe", "#94a3b8"),
        ("builtin_paint", "Paint", "mspaint.exe", "", "mspaint.exe", "#f472b6"),
        ("builtin_terminal", "Terminal", APPS["terminal"], "", "windowsterminal.exe", "#4ade80"),
        ("builtin_discord", "Discord", APPS["discord"], "--processStart Discord.exe", "discord.exe", "#818cf8"),
        ("builtin_vscode", "VS Code", APPS["vscode"], "", "code.exe", "#60a5fa"),
        ("builtin_antigravity", "Antigravity", APPS["antigravity"], "", "antigravity.exe", "#c084fc"),
        ("builtin_steam", "Steam", r"C:\Program Files (x86)\Steam\steam.exe", "", "steam.exe", "#38bdf8"),
        ("builtin_riot", "Riot Client", r"E:\Riot Games\Riot Client\RiotClientServices.exe", "", "riotclientservices.exe", "#f87171"),
    ]
    for bid, blabel, btgt, bargs, bproc, bcol in builtins:
        png_path = os.path.join(ICON_DIR, f"{bid}.png")
        resolved = btgt if ("\\" in btgt or "/" in btgt) else (shutil.which(btgt) or "")
        if resolved and os.path.exists(resolved) and not os.path.exists(png_path):
            extract_jobs.append({"src": resolved, "png": png_path})
        if blabel.lower() not in existing_names and bid not in catalog:
            catalog[bid] = {
                "id": bid,
                "label": blabel,
                "target": btgt,
                "args": bargs,
                "proc": bproc,
                "icon_id": bid,
                "has_icon": False,
                "color": bcol,
            }

    if extract_jobs:
        _extract_icons_ps(extract_jobs)

    for app_id, entry in catalog.items():
        png_path = os.path.join(ICON_DIR, f"{app_id}.png")
        if os.path.exists(png_path):
            entry["has_icon"] = True
            entry["color"] = _compute_icon_accent(png_path, entry["color"])

    with APPS_LOCK:
        APP_CATALOG.clear()
        APP_CATALOG.update(catalog)
        changed = False
        by_label = {e["label"].lower(): e for e in catalog.values()}
        for k, sl in SLOTS.items():
            iid = sl.get("icon_id", "")
            png_path = os.path.join(ICON_DIR, f"{iid}.png")
            if (not iid or not os.path.exists(png_path)) and sl.get("label", "").lower() in by_label:
                matched = by_label[sl["label"].lower()]
                if matched.get("has_icon"):
                    SLOTS[k] = dict(matched)
                    changed = True
                    continue
            if iid and os.path.exists(png_path):
                new_col = _compute_icon_accent(png_path, sl.get("color", "#6366f1"))
                if not sl.get("has_icon") or sl.get("color") != new_col:
                    sl["has_icon"] = True
                    sl["color"] = new_col
                    changed = True
        if changed:
            SLOTS_REV += 1
            _save_slots_locked()

    with CONFIG_LOCK:
        cfg_changed = False
        by_label = {e["label"].lower(): e for e in catalog.values()}
        for tab in CONFIG.get("tabs", []):
            for tile in tab.get("tiles", []):
                if tile.get("type") != "app":
                    continue
                iid = tile.get("icon_id", "")
                png_path = os.path.join(ICON_DIR, f"{iid}.png")
                if (not iid or not os.path.exists(png_path)) and tile.get("label", "").lower() in by_label:
                    matched = by_label[tile["label"].lower()]
                    if matched.get("has_icon"):
                        for k in ("label", "target", "args", "proc", "icon_id", "has_icon", "color"):
                            tile[k] = matched[k]
                        cfg_changed = True
                        continue
                if iid and os.path.exists(png_path):
                    new_col = _compute_icon_accent(png_path, tile.get("color", "#6366f1"))
                    if not tile.get("has_icon") or tile.get("color") != new_col:
                        tile["has_icon"] = True
                        tile["color"] = new_col
                        cfg_changed = True
        if cfg_changed:
            global CONFIG_REV
            CONFIG_REV += 1
            _save_config_locked()
    print(f"Scanned {len(catalog)} PC apps")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.SetProcessDPIAware()
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9


def press_key(vk):
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)


def press_combo(vks):
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, 2, 0)


def _find_window_for_procs(proc_names):
    found = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
SW_SHOW = 5
_LAST_LAUNCH_TS = {}


def _bring_to_front(hwnd):
    if not hwnd:
        return
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)
        fg = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        pass


def _resolve_proc_names(target, args="", proc_name=""):
    names = set()
    if proc_name:
        names.add(proc_name.lower())
    base = os.path.basename(target or "").lower()
    if base:
        if base in ("wt.exe", "windowsterminal.exe"):
            names.update({"wt.exe", "windowsterminal.exe"})
        elif base in ("code", "code.cmd", "code.exe"):
            names.add("code.exe")
        elif base in ("antigravity", "antigravity.cmd", "antigravity.exe"):
            names.add("antigravity.exe")
        elif base == "update.exe" and args:
            m = re.search(r"--processStart\s+([^\s\"']+)", args, re.IGNORECASE)
            if m:
                names.add(os.path.basename(m.group(1)).lower())
        elif base.endswith(".exe"):
            names.add(base)
    return names


def _find_window_for_procs(proc_names, label=""):
    found = []
    title_found = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    lbl_low = (label or "").strip().lower()

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if hproc:
            try:
                buf = ctypes.create_unicode_buffer(512)
                size = wintypes.DWORD(512)
                if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                    exe = os.path.basename(buf.value).lower()
                    if exe in proc_names:
                        found.append(hwnd)
                        return False
            finally:
                kernel32.CloseHandle(hproc)
        if lbl_low and "explorer.exe" not in proc_names:
            tbuf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, tbuf, length + 1)
            if lbl_low in tbuf.value.lower():
                title_found.append(hwnd)
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    if found:
        return found[0]
    return title_found[0] if title_found else None


def _focus_after_launch(proc_names, label=""):
    for _ in range(20):
        time.sleep(0.25)
        hwnd = _find_window_for_procs(proc_names, label)
        if hwnd:
            _bring_to_front(hwnd)
            return


def _is_app_installed(target):
    if not target:
        return False
    if "\\" in target or "/" in target:
        return os.path.exists(target)
    return shutil.which(target) is not None


def focus_or_launch(name):
    proc_names = APP_PROCS.get(name)
    label = APP_LABELS.get(name, name)
    if proc_names and name != "arke":
        hwnd = _find_window_for_procs(proc_names, label)
        if hwnd:
            _bring_to_front(hwnd)
            return True, ""
    return launch_app(name)


def launch_app(name):
    target = APPS.get(name, "")
    label = APP_LABELS.get(name, name)
    proc_names = APP_PROCS.get(name) or _resolve_proc_names(target)
    if not _is_app_installed(target):
        msg = f"{label} is not installed on this PC."
        print("App not installed:", name, target)
        return False, msg
    with APPS_LOCK:
        now = time.monotonic()
        if now - _LAST_LAUNCH_TS.get(name, 0.0) < 1.5:
            return True, ""
        _LAST_LAUNCH_TS[name] = now
    try:
        if name == "discord" and os.path.exists(target):
            subprocess.Popen([target, "--processStart", "Discord.exe"])
        elif os.path.exists(target):
            os.startfile(target)
        else:
            subprocess.Popen(target, shell=True)
        if proc_names and name != "arke":
            threading.Thread(target=_focus_after_launch, args=(proc_names, label), daemon=True).start()
        return True, ""
    except Exception as e:
        print("Failed to launch", name, ":", e)
        return False, f"Failed to launch {label}: {e}"


def _launch_target(label, target, args="", proc_name=""):
    proc_names = _resolve_proc_names(target, args, proc_name)
    is_explorer = "explorer.exe" in proc_names
    if proc_names and not is_explorer:
        hwnd = _find_window_for_procs(proc_names, label)
        if hwnd:
            _bring_to_front(hwnd)
            _record_app_usage(target, proc_name)
            return True, ""
    if not _is_app_installed(target):
        msg = f"{label} is not installed on this PC."
        print("App not installed:", label, target)
        return False, msg
    key = f"{label}|{target}".lower()
    with APPS_LOCK:
        now = time.monotonic()
        if now - _LAST_LAUNCH_TS.get(key, 0.0) < 1.5:
            return True, ""
        _LAST_LAUNCH_TS[key] = now
    try:
        if args:
            arg_list = shlex.split(args, posix=False)
            subprocess.Popen([target] + arg_list)
        elif os.path.exists(target):
            os.startfile(target)
        else:
            subprocess.Popen(target, shell=True)
        _record_app_usage(target, proc_name)
        if proc_names and not is_explorer:
            threading.Thread(target=_focus_after_launch, args=(proc_names, label), daemon=True).start()
        return True, ""
    except Exception as e:
        print("Failed to launch", label, ":", e)
        return False, f"Failed to launch {label}: {e}"


def focus_or_launch_slot(slot_id):
    with APPS_LOCK:
        sl = SLOTS.get(slot_id)
        if not sl:
            return None, "Unknown slot"
        label = sl.get("label", slot_id)
        target = sl.get("target", "")
        args = sl.get("args", "")
        proc_name = sl.get("proc", "")
    return _launch_target(label, target, args, proc_name)


def _find_tile_locked(tile_id):
    for tab in CONFIG.get("tabs", []):
        for tile in tab.get("tiles", []):
            if tile.get("id") == tile_id:
                return tab, tile
    return None, None


def run_tile(tile_id):
    with CONFIG_LOCK:
        _tab, tile = _find_tile_locked(tile_id)
        if not tile:
            return None, "Unknown tile"
        tcopy = dict(tile)
    ttype = tcopy.get("type")
    if ttype == "app":
        ok, err = _launch_target(tcopy.get("label", "App"), tcopy.get("target", ""), tcopy.get("args", ""), tcopy.get("proc", ""))
        if ok:
            print("Tile App:", tcopy.get("label"))
        return ok, err
    if ttype == "key":
        return run_command(tcopy.get("cmd", ""))
    if ttype == "hotkey":
        cmd = tcopy.get("cmd", "")
        if cmd in HOTKEYS:
            return run_command(cmd)
        vks = _parse_hotkey_str(tcopy.get("keys", ""))
        if vks:
            press_combo(vks)
            print("Custom Hotkey:", tcopy.get("keys"))
            return True, ""
        return False, "Invalid hotkey configuration."
    if ttype == "system":
        return run_command(tcopy.get("cmd", ""))
    if ttype == "scene":
        target_tab_id = tcopy.get("tab_id", "coding")
        with CONFIG_LOCK:
            apps = []
            for tab in CONFIG.get("tabs", []):
                if tab.get("id") == target_tab_id:
                    apps = [dict(x) for x in tab.get("tiles", []) if x.get("type") == "app"]
                    break
        missing = []
        for a in apps:
            ok, _err = _launch_target(a.get("label", "App"), a.get("target", ""), a.get("args", ""), a.get("proc", ""))
            if not ok:
                missing.append(a.get("label", "App"))
        print("Scene:", target_tab_id)
        if missing:
            return False, "Not installed: " + ", ".join(missing)
        return True, ""
    return True, ""


def run_command(cmd):
    if cmd in KEYS:
        press_key(KEYS[cmd])
        print("Key:", cmd)
        if cmd in ("prev", "play_pause", "next"):
            _media_dirty.set()
            _wake_event.set()
            def _delayed_wake():
                _media_dirty.set()
                _wake_event.set()
            threading.Timer(0.2, _delayed_wake).start()
        return True, ""
    if cmd in HOTKEYS:
        press_combo(HOTKEYS[cmd])
        print("Hotkey:", cmd)
        return True, ""
    if cmd in SLOTS:
        ok, err = focus_or_launch_slot(cmd)
        if ok:
            print("Slot:", cmd)
        return ok, err
    if cmd in APPS:
        ok, err = focus_or_launch(cmd)
        if ok:
            print("App:", cmd)
        return ok, err
    if cmd == "scene_coding":
        missing = []
        for sk in ("code_0", "code_1", "code_2"):
            ok, _err = focus_or_launch_slot(sk)
            if not ok:
                with APPS_LOCK:
                    missing.append(SLOTS.get(sk, {}).get("label", sk))
        print("Scene: coding")
        if missing:
            return False, "Not installed: " + ", ".join(missing)
        return True, ""
    if cmd == "lock":
        user32.LockWorkStation()
        print("System: lock")
        return True, ""
    if cmd == "display_off":
        user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2)
        print("System: display_off")
        return True, ""
    if cmd == "shutdown":
        subprocess.Popen(
            ["shutdown", "/s", "/t", "0"],
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        print("System: shutdown")
        return True, ""
    if cmd == "sleep":
        subprocess.Popen(
            ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        print("System: sleep")
        return True, ""
    return None, "Unknown command"


def _strip_num(val, unit):
    return val.replace(" " + unit, "").replace(unit, "").strip()


def _parse_lhm(data):
    cpu = {"temp": "--", "load": "--", "power": "--"}
    gpu = {"temp": "--", "load": "--", "power": "--", "fan": "--"}
    vram = {"temp": "--", "load": "--"}
    ram = {"load": "--", "used_gb": "--"}

    igpu_fallback = {"temp": "--", "load": "--", "power": "--"}

    def walk(node, hw_kind="", hw_name="", cat=""):
        text = node.get("Text", "")
        img = (node.get("ImageURL", "") or "").lower()
        t_low = text.lower()

        if "cpu" in img:
            hw_kind = "cpu"
            hw_name = t_low
            cat = ""
        elif "nvidia" in img or "ati" in img or ("intel" in img and "gpu" in t_low):
            if "radeon(tm) graphics" in t_low:
                hw_kind = "igpu"
            else:
                hw_kind = "gpu"
            hw_name = t_low
            cat = ""
        elif "ram" in img or t_low in ("total memory", "virtual memory"):
            hw_kind = "ram"
            hw_name = t_low
            cat = ""

        if t_low in ("temperatures", "load", "powers", "fans", "data"):
            cat = t_low

        val = node.get("Value", "")
        if val:
            if hw_kind == "cpu":
                if cat == "temperatures" and "°C" in val:
                    v = _strip_num(val, "°C")
                    if "tctl" in t_low or "package" in t_low or "tdie" in t_low:
                        cpu["temp"] = v
                    elif cpu["temp"] == "--":
                        cpu["temp"] = v
                elif cat == "load" and "%" in val:
                    v = _strip_num(val, "%")
                    if "total" in t_low:
                        cpu["load"] = v
                    elif cpu["load"] == "--":
                        cpu["load"] = v
                elif cat == "powers" and "W" in val:
                    v = _strip_num(val, "W")
                    if "package" in t_low:
                        cpu["power"] = v
                    elif cpu["power"] == "--":
                        cpu["power"] = v

            elif hw_kind == "gpu":
                if cat == "temperatures" and "°C" in val:
                    v = _strip_num(val, "°C")
                    if "core" in t_low and gpu["temp"] == "--":
                        gpu["temp"] = v
                    elif ("memory" in t_low or "vram" in t_low or "junction" in t_low) and vram["temp"] == "--":
                        vram["temp"] = v
                elif cat == "load" and "%" in val:
                    v = _strip_num(val, "%")
                    if "gpu core" in t_low and gpu["load"] == "--":
                        gpu["load"] = v
                    elif t_low == "gpu memory" and vram["load"] == "--":
                        vram["load"] = v
                elif cat == "powers" and "W" in val:
                    v = _strip_num(val, "W")
                    if "package" in t_low or "core" in t_low or gpu["power"] == "--":
                        gpu["power"] = v
                elif cat == "fans" and "RPM" in val:
                    v = _strip_num(val, "RPM")
                    if gpu["fan"] == "--":
                        gpu["fan"] = v

            elif hw_kind == "igpu":
                if cat == "temperatures" and "°C" in val and igpu_fallback["temp"] == "--":
                    igpu_fallback["temp"] = _strip_num(val, "°C")
                elif cat == "load" and "%" in val and igpu_fallback["load"] == "--":
                    igpu_fallback["load"] = _strip_num(val, "%")
                elif cat == "powers" and "W" in val and igpu_fallback["power"] == "--":
                    igpu_fallback["power"] = _strip_num(val, "W")

            elif hw_kind == "ram" and hw_name == "total memory":
                if cat == "load" and "%" in val and ram["load"] == "--":
                    ram["load"] = _strip_num(val, "%")
                elif cat == "data" and "GB" in val and "used" in t_low and ram["used_gb"] == "--":
                    ram["used_gb"] = _strip_num(val, "GB")

        for child in node.get("Children", []):
            walk(child, hw_kind, hw_name, cat)

    walk(data)
    for k in ("temp", "load", "power"):
        if gpu[k] == "--" and igpu_fallback[k] != "--":
            gpu[k] = igpu_fallback[k]

    return {"cpu": cpu, "gpu": gpu, "vram": vram, "ram": ram}


_active_lhm_url = None


def fetch_lhm_stats():
    global _active_lhm_url
    urls = ([_active_lhm_url] + [u for u in LHM_URLS if u != _active_lhm_url]) if _active_lhm_url else LHM_URLS
    for url in urls:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            _active_lhm_url = url
            return _parse_lhm(data)
        except Exception:
            if url == _active_lhm_url:
                _active_lhm_url = None
            continue
    return {
        "cpu": {"temp": "--", "load": "--", "power": "--"},
        "gpu": {"temp": "--", "load": "--", "power": "--", "fan": "--"},
        "vram": {"temp": "--", "load": "--"},
        "ram": {"load": "--", "used_gb": "--"},
    }


def _compute_accent(img):
    try:
        small = img.resize((24, 24))
        best = None
        best_score = -1.0
        for r, g, b in small.getdata():
            mx = max(r, g, b)
            mn = min(r, g, b)
            if mx < 45 or mn > 225:
                continue
            sat = (mx - mn) / float(mx) if mx else 0.0
            score = sat * 2.0 + (mx / 255.0) * 0.5
            if score > best_score:
                best_score = score
                best = (r, g, b)
        if best:
            r, g, b = best
            # Lift dark colors slightly so they look vibrant on dark UI
            r = min(255, max(70, int(r * 1.1)))
            g = min(255, max(70, int(g * 1.1)))
            b = min(255, max(70, int(b * 1.1)))
            return "#%02x%02x%02x" % (r, g, b)
    except Exception:
        pass
    return "#6366f1"


def _process_thumbnail(raw_bytes):
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    accent = _compute_accent(img)
    img.thumbnail((96, 96))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=82)
    return out.getvalue(), accent


_media_mgr = None
_mgr_token = None
_attached_session = None
_session_tokens = []
_media_dirty = threading.Event()
_media_dirty.set()
_session_changed = threading.Event()
_session_changed.set()
_media_pos_ts = 0.0
_cached_track_key = None
_cached_thumb_bytes = b""
_cached_accent = "#6366f1"
_thumb_rev = 0


def _on_session_changed(_mgr, _args):
    _session_changed.set()
    _media_dirty.set()
    _wake_event.set()


def _on_media_event(_session, _args):
    _media_dirty.set()
    _wake_event.set()


def _detach_session():
    global _attached_session, _session_tokens
    if _attached_session is not None:
        for fn_name, tok in _session_tokens:
            try:
                getattr(_attached_session, fn_name)(tok)
            except Exception:
                pass
    _attached_session = None
    _session_tokens = []


def _attach_session(session):
    global _attached_session, _session_tokens
    _detach_session()
    if session is None:
        return
    _attached_session = session
    for add_fn, rem_fn in (
        ("add_media_properties_changed", "remove_media_properties_changed"),
        ("add_playback_info_changed", "remove_playback_info_changed"),
        ("add_timeline_properties_changed", "remove_timeline_properties_changed"),
    ):
        try:
            tok = getattr(session, add_fn)(_on_media_event)
            _session_tokens.append((rem_fn, tok))
        except Exception:
            pass


def _get_best_session(mgr):
    s = mgr.get_current_session()
    if s is not None:
        return s
    try:
        all_s = mgr.get_sessions()
        if all_s and all_s.size > 0:
            return all_s.get_at(0)
    except Exception:
        pass
    return None


async def _read_media_async():
    global _media_mgr, _mgr_token, _media_pos_ts
    global _cached_track_key, _cached_thumb_bytes, _cached_accent, _thumb_rev
    if _media_mgr is None:
        _media_mgr = await MediaManager.request_async()
        try:
            _mgr_token = _media_mgr.add_current_session_changed(_on_session_changed)
        except Exception:
            pass

    if _session_changed.is_set() or _attached_session is None:
        _session_changed.clear()
        try:
            session = _get_best_session(_media_mgr)
        except Exception:
            _detach_session()
            _media_mgr = await MediaManager.request_async()
            try:
                _mgr_token = _media_mgr.add_current_session_changed(_on_session_changed)
            except Exception:
                pass
            session = _get_best_session(_media_mgr)
        _attach_session(session)
    else:
        session = _attached_session

    if not session:
        _media_pos_ts = 0.0
        if _cached_track_key is not None:
            _cached_track_key = None
            _cached_thumb_bytes = b""
            _cached_accent = "#6366f1"
            _thumb_rev += 1
        return {
            "title": "Nothing Playing",
            "artist": "",
            "playing": False,
            "has_thumb": False,
            "thumb_rev": _thumb_rev,
            "accent": _cached_accent,
            "pos": 0,
            "dur": 0,
        }

    info = await session.try_get_media_properties_async()
    pb = session.get_playback_info()
    playing = pb.playback_status == PlaybackStatus.PLAYING
    title = info.title or "Unknown Title"
    artist = info.artist or ""

    pos_s = 0.0
    dur_s = 0.0
    try:
        tl = session.get_timeline_properties()
        if tl:
            start_s = tl.start_time.total_seconds() if getattr(tl, "start_time", None) else 0.0
            end_s = tl.end_time.total_seconds() if getattr(tl, "end_time", None) else 0.0
            raw_pos = tl.position.total_seconds() if getattr(tl, "position", None) else 0.0
            dur_s = max(0.0, end_s - start_s)
            pos_s = max(0.0, raw_pos - start_s)
            if playing and dur_s > 0:
                lut = getattr(tl, "last_updated_time", None)
                if lut is not None:
                    try:
                        now_dt = datetime.now(lut.tzinfo or timezone.utc)
                        delta = (now_dt - lut).total_seconds()
                        if 0.0 < delta < 7200.0:
                            pos_s += delta
                    except Exception:
                        pass
            if dur_s > 0 and pos_s > dur_s:
                pos_s = dur_s
    except Exception:
        pass
    _media_pos_ts = time.monotonic()

    track_key = (title, artist)
    need_thumb = (track_key != _cached_track_key) or (bool(info.thumbnail) and not _cached_thumb_bytes)
    if need_thumb:
        _cached_track_key = track_key
        new_bytes = b""
        new_accent = "#6366f1"
        if info.thumbnail:
            try:
                stream = await info.thumbnail.open_read_async()
                size = stream.size
                if size and size < 2_000_000:
                    reader = DataReader(stream)
                    await reader.load_async(size)
                    buf = bytearray(size)
                    reader.read_bytes(buf)
                    new_bytes, new_accent = _process_thumbnail(bytes(buf))
            except Exception:
                pass
        _cached_thumb_bytes = new_bytes
        _cached_accent = new_accent
        _thumb_rev += 1

    return {
        "title": title,
        "artist": artist,
        "playing": playing,
        "has_thumb": bool(_cached_thumb_bytes),
        "thumb_rev": _thumb_rev,
        "accent": _cached_accent,
        "pos": round(pos_s, 1),
        "dur": round(dur_s, 1),
    }


STATE_LOCK = threading.Lock()
_wake_event = threading.Event()
STATE = {
    "boot": BOOT_ID,
    "stats": {
        "cpu": {"temp": "--", "load": "--", "power": "--"},
        "gpu": {"temp": "--", "load": "--", "power": "--", "fan": "--"},
        "vram": {"temp": "--", "load": "--"},
        "ram": {"load": "--", "used_gb": "--"},
    },
    "media": {
        "title": "Nothing Playing" if MEDIA_OK else "Install winsdk/winrt",
        "artist": "",
        "playing": False,
        "has_thumb": False,
        "thumb_rev": 0,
        "accent": "#6366f1",
        "pos": 0,
        "dur": 0,
    },
    "thumb_bytes": b"",
    "weather": {"text": ""},
    "audio": [0] * 32,
}

WMO_CODES = {
    0: "Clear",
    1: "Mostly Clear",
    2: "Partly Cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Fog",
    51: "Drizzle",
    53: "Drizzle",
    55: "Drizzle",
    61: "Rain",
    63: "Rain",
    65: "Heavy Rain",
    71: "Snow",
    73: "Snow",
    75: "Heavy Snow",
    80: "Showers",
    81: "Showers",
    82: "Heavy Showers",
    95: "Storm",
    96: "Storm",
    99: "Storm",
}
_GEO_CACHE = None


def _get_geo():
    global _GEO_CACHE
    if _GEO_CACHE is not None:
        return _GEO_CACHE
    for url in ("http://ip-api.com/json/?fields=city,lat,lon", "https://ipapi.co/json/"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "StartDeck/1.0"})
            with urllib.request.urlopen(req, timeout=4) as r:
                d = json.loads(r.read().decode("utf-8"))
            lat = d.get("lat") if "lat" in d else d.get("latitude")
            lon = d.get("lon") if "lon" in d else d.get("longitude")
            city = d.get("city") or ""
            if lat is not None and lon is not None:
                _GEO_CACHE = (float(lat), float(lon), str(city))
                return _GEO_CACHE
        except Exception:
            continue
    return None


def _fetch_weather():
    geo = _get_geo()
    if not geo:
        return {"text": ""}
    lat, lon, city = geo
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat:.4f}&longitude={lon:.4f}"
        "&current=temperature_2m,weather_code"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "StartDeck/1.0"})
        with urllib.request.urlopen(req, timeout=5) as r:
            d = json.loads(r.read().decode("utf-8"))
        cur = d.get("current") or {}
        temp = cur.get("temperature_2m")
        code = cur.get("weather_code")
        if temp is None:
            return {"text": ""}
        desc = WMO_CODES.get(int(code) if code is not None else -1, "Weather")
        txt = f"{round(float(temp))}\u00b0C \u2022 {desc}" + (f" \u2022 {city}" if city else "")
        return {"text": txt}
    except Exception:
        return {"text": ""}


def _weather_loop():
    while True:
        w = _fetch_weather()
        if w.get("text"):
            with STATE_LOCK:
                STATE["weather"] = w
        time.sleep(900)


_embedded_stats = None
_embedded_stats_ts = 0.0
_sensor_proc = None


def _stop_sensor_helper():
    global _sensor_proc
    p = _sensor_proc
    _sensor_proc = None
    if p is not None and p.poll() is None:
        try:
            if p.stdin:
                p.stdin.close()
            p.wait(timeout=2)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass


atexit.register(_stop_sensor_helper)


_audio_proc = None


def _stop_audio_helper():
    global _audio_proc
    p = _audio_proc
    _audio_proc = None
    if p is not None and p.poll() is None:
        try:
            if p.stdin:
                p.stdin.close()
            p.wait(timeout=2)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass


atexit.register(_stop_audio_helper)


def _audio_helper_loop():
    global _audio_proc
    while True:
        if not os.path.exists(AUDIO_HELPER):
            time.sleep(5)
            continue
        try:
            proc = subprocess.Popen(
                [AUDIO_HELPER],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            _audio_proc = proc
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    arr = json.loads(line)
                    if isinstance(arr, list) and len(arr) == 32:
                        with STATE_LOCK:
                            STATE["audio"] = arr
                except Exception:
                    pass
            proc.wait()
        except Exception as e:
            print("Audio helper error:", e)
        _audio_proc = None
        time.sleep(3)


def _sensor_helper_loop():
    global _sensor_proc, _embedded_stats, _embedded_stats_ts
    while True:
        if not os.path.exists(SENSOR_HELPER):
            time.sleep(5)
            continue
        try:
            proc = subprocess.Popen(
                [SENSOR_HELPER],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            _sensor_proc = proc
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                    # Non-admin runs report 0.0 for CPU temp/power; normalize to "--"
                    for fld in ("temp", "power"):
                        v = d.get("cpu", {}).get(fld, "--")
                        try:
                            if float(v) <= 0.0:
                                d["cpu"][fld] = "--"
                        except Exception:
                            pass
                    with STATE_LOCK:
                        _embedded_stats = d
                        _embedded_stats_ts = time.monotonic()
                except Exception:
                    pass
            proc.wait()
        except Exception as e:
            print("Sensor helper error:", e)
        _sensor_proc = None
        time.sleep(3)


def _poller_loop():
    global _media_mgr
    loop = None
    if MEDIA_OK:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    last_lhm = 0.0
    last_media_sync = 0.0
    last_sig = None
    stats = STATE["stats"]
    media = STATE["media"]
    while True:
        now_m = time.monotonic()
        if now_m - last_lhm >= 1.5:
            with STATE_LOCK:
                emb = _embedded_stats
                emb_age = now_m - _embedded_stats_ts
            if emb is not None and emb_age < 5.0:
                if emb.get("cpu", {}).get("temp", "--") != "--":
                    stats = emb
                else:
                    lhm = fetch_lhm_stats()
                    stats = lhm if lhm.get("cpu", {}).get("temp", "--") != "--" else emb
            else:
                stats = fetch_lhm_stats()
            last_lhm = now_m

        if MEDIA_OK and loop is not None:
            # Cheap local check so new sessions or playback changes are never missed
            if _media_mgr is not None and not _media_dirty.is_set():
                try:
                    cur = _get_best_session(_media_mgr)
                    if cur is None:
                        sig = None
                    else:
                        pb = cur.get_playback_info()
                        sig = (cur.source_app_user_model_id, int(pb.playback_status))
                    if sig != last_sig:
                        last_sig = sig
                        _session_changed.set()
                        _media_dirty.set()
                    elif cur is not None and (now_m - last_media_sync >= 3.0):
                        _media_dirty.set()
                except Exception:
                    _detach_session()
                    _media_mgr = None
                    _session_changed.set()
                    _media_dirty.set()

            if _media_dirty.is_set():
                _media_dirty.clear()
                last_media_sync = now_m
                try:
                    media = loop.run_until_complete(_read_media_async())
                    if _attached_session is not None:
                        pb = _attached_session.get_playback_info()
                        last_sig = (_attached_session.source_app_user_model_id, int(pb.playback_status))
                    else:
                        last_sig = None
                except Exception:
                    _detach_session()
                    _media_mgr = None
                    _session_changed.set()
                    last_sig = None
                    media = {
                        "title": "Nothing Playing",
                        "artist": "",
                        "playing": False,
                        "has_thumb": False,
                        "thumb_rev": _thumb_rev,
                        "accent": "#6366f1",
                        "pos": 0,
                        "dur": 0,
                    }

        with STATE_LOCK:
            STATE["stats"] = stats
            STATE["media"] = media
            STATE["thumb_bytes"] = _cached_thumb_bytes

        _wake_event.wait(timeout=1.5)
        _wake_event.clear()


HTML = """<!DOCTYPE html>
<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>PlayBook Stream Deck</title>
<style>
  * { box-sizing: border-box; -webkit-box-sizing: border-box; }
  html, body {
    background: #0e0e12;
    color: #f1f5f9;
    font-family: Roboto, Arial, sans-serif;
    margin: 0;
    padding: 6px;
    height: 100%;
    box-sizing: border-box;
    overflow: hidden;
  }
  table.shell {
    position: relative;
    z-index: 1;
    width: 100%;
    height: 100%;
    border-collapse: collapse;
    table-layout: fixed;
  }
  td.maincell {
    vertical-align: top;
    height: 89%;
    padding: 0;
  }
  td.navcell {
    vertical-align: bottom;
    height: 11%;
    padding: 4px 4px 2px 4px;
  }
  #main_area {
    width: 100%;
    height: 100%;
    overflow: hidden;
  }
  .deck_row {
    width: 100%;
    overflow: hidden;
  }
  table.row_tbl {
    width: 100%;
    height: 100%;
    border-collapse: separate;
    border-spacing: 0;
    table-layout: fixed;
  }
  td.col_gap {
    padding: 0;
    border: 0;
    background: transparent;
  }
  .card {
    text-align: center;
    vertical-align: middle;
    border-radius: 16px;
    background: #1a1a22;
    border: 1px solid #2b2b38;
    font-size: 14px;
    font-weight: bold;
    padding: 4px;
  }
  td.stat {
    background: rgba(21, 25, 36, 0.78);
    border-color: #263044;
    cursor: pointer;
  }
  .label {
    font-size: 11px;
    color: #94a3b8;
    text-transform: uppercase;
    letter-spacing: 1px;
    display: block;
  }
  .val {
    font-size: 22px;
    font-weight: bold;
    color: #38bdf8;
    display: block;
    margin: 1px 0;
  }
  .val.gpu  { color: #4ade80; }
  .val.vram { color: #fbbf24; }
  .val.warn { color: #fbbf24; }
  .val.hot  { color: #f87171; }
  .sub {
    font-size: 11px;
    color: #64748b;
    font-weight: normal;
    display: block;
  }

  .card.nowplay {
    width: 100%;
    height: 100%;
    background: rgba(28, 25, 43, 0.76);
    border: 1px solid #342d52;
    padding: 8px 14px;
    text-align: left;
    position: relative;
    overflow: hidden;
  }
  table.np_layout {
    width: 100%;
    height: 100%;
    border-collapse: collapse;
    table-layout: fixed;
  }
  table.np_layout td.np_row_fit {
    height: 1px;
    padding: 0;
  }
  table.np_layout td.np_row_stage {
    height: 100%;
    padding: 0;
  }
  .np_stage {
    position: relative;
    width: 100%;
    height: 100%;
    overflow: hidden;
  }
  table.np_float_tbl {
    position: relative;
    z-index: 1;
    width: 100%;
    height: 100%;
    border-collapse: collapse;
  }
  table.np_top {
    width: 100%;
    border-collapse: collapse;
  }
  table.np_top td {
    vertical-align: middle;
    padding: 0;
  }
  table.player {
    width: 100%;
    height: 100%;
    border-collapse: collapse;
  }
  table.player td {
    vertical-align: middle;
    padding: 0;
  }
  #thumb {
    width: 44px;
    height: 44px;
    border-radius: 10px;
    background: #2b2540;
    display: block;
  }
  #song {
    font-size: 16px;
    font-weight: bold;
    color: #f8fafc;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    padding-left: 10px;
  }
  #artist {
    font-size: 12px;
    color: #cbd5e1;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    padding-left: 10px;
    margin-top: 2px;
  }
  .ctrl {
    width: 64px;
    height: 50px;
    border-radius: 14px;
    background: rgba(28, 25, 48, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.25);
    box-shadow: 0 10px 24px rgba(0, 0, 0, 0.55);
    text-align: center;
    display: inline-block;
    vertical-align: middle;
    margin: 0 8px;
    cursor: pointer;
    padding-top: 13px;
    box-sizing: border-box;
  }
  .ctrl.primary {
    width: 128px;
    height: 56px;
    border-radius: 16px;
    background: #6366f1;
    border-color: #818cf8;
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.6), 0 0 20px rgba(99, 102, 241, 0.35);
    padding-top: 13px;
  }
  #clk_play_card .ctrl.primary {
    width: 72px;
    height: 48px;
    border-radius: 14px;
    padding-top: 11px;
    margin: 0;
  }
  #clk_play_card .ctrl.primary svg {
    width: 24px;
    height: 24px;
  }
  .ctrl:active { opacity: 0.75; }
  .ctrl svg { width: 22px; height: 22px; margin: 0 auto; display: block; }
  .ctrl.primary svg { width: 28px; height: 28px; }
  .prog_wrap {
    width: 100%;
    height: 5px;
    background: #2c2745;
    border-radius: 3px;
    overflow: hidden;
    margin: 6px 0;
  }
  #prog_bar {
    width: 0%;
    height: 5px;
    background: #6366f1;
  }

  .card.clk_wrap {
    position: relative;
    width: 100%;
    height: 100%;
    background: rgba(14, 14, 18, 0.70);
    border: 1px solid #1e1e28;
    display: table;
  }
  .clk_apk_bar {
    position: absolute;
    bottom: 12px;
    left: 12px;
    right: 12px;
    text-align: center;
    z-index: 4;
  }
  .clk_ver_bar {
    position: absolute;
    top: 8px;
    left: 12px;
    right: 12px;
    text-align: center;
    font-size: 11px;
    color: #64748b;
    z-index: 3;
    pointer-events: none;
  }
  .clk_apk_btn {
    display: inline-block;
    padding: 8px 16px;
    border-radius: 999px;
    background: rgba(14, 165, 233, 0.22);
    border: 1px solid rgba(56, 189, 248, 0.65);
    color: #e0f2fe;
    font-size: 13px;
    font-weight: bold;
    text-decoration: none;
  }
  .clk_pwr_btn {
    width: 100%;
    height: 100%;
    display: block;
    border-radius: 14px;
    background: rgba(239, 68, 68, 0.24);
    border: 1px solid rgba(248, 113, 113, 0.60);
    color: #fecaca;
    font-size: 16px;
    font-weight: bold;
    cursor: pointer;
  }
  .clk_pwr_btn.armed {
    background: rgba(245, 158, 11, 0.28);
    border-color: #fbbf24;
    color: #fef3c7;
  }
  .clk_wake_btn {
    width: 100%;
    height: 100%;
    display: block;
    border-radius: 14px;
    background: rgba(16, 185, 129, 0.26);
    border: 1px solid rgba(52, 211, 153, 0.65);
    color: #d1fae5;
    font-size: 16px;
    font-weight: bold;
    cursor: pointer;
  }

  td.btn { cursor: pointer; border: 2px solid #2d3246; }
  td.vol  { background: #1a212e; border-color: #2d3748; }
  td.app  { background: #1a1a22; border-color: #2d2d3a; }
  td.code { background: #161f36; border-color: #283a66; }
  td.game { background: #1a2420; border-color: #294438; }
  td.sys  { background: #24191c; border-color: #4a2a33; }
  td.btn:active { background: #312e81; border-color: #6366f1; }
  td.btn svg { width: 32px; height: 32px; display: block; margin: 0 auto 4px auto; }

  .nav_wrap {
    position: relative;
    width: 100%;
    height: 100%;
    overflow: hidden;
  }
  table.nav {
    position: relative;
    z-index: 1;
    width: 100%;
    height: 100%;
    border-collapse: separate;
    border-spacing: 8px 4px;
    table-layout: fixed;
  }
  td.tab {
    text-align: center;
    vertical-align: middle;
    border-radius: 12px;
    background: rgba(22, 22, 29, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.22);
    box-shadow: 0 6px 16px rgba(0, 0, 0, 0.48);
    color: #94a3b8;
    font-size: 13px;
    font-weight: bold;
    cursor: pointer;
    padding: 6px 2px;
  }
  td.tab.active {
    background: rgba(39, 37, 70, 0.86);
    border-color: #6366f1;
    box-shadow: 0 6px 18px rgba(99, 102, 241, 0.35);
    color: #ffffff;
  }

  .clock_box {
    display: table-cell;
    vertical-align: middle;
    text-align: center;
    padding: 12px 10px;
    cursor: pointer;
  }
  #clk_time {
    font-size: 86px;
    font-weight: bold;
    color: #f8fafc;
    letter-spacing: 2px;
    line-height: 1.05;
  }
  #clk_date {
    font-size: 20px;
    color: #94a3b8;
    margin-top: 6px;
  }
  #clk_temps {
    display: inline-block;
    margin-top: 16px;
    padding: 8px 18px;
    border-radius: 20px;
    background: #181c28;
    border: 1px solid #283044;
    font-size: 16px;
    color: #cbd5e1;
  }
  .pomo_big {
    font-size: 28px;
    color: #fbbf24;
    display: block;
    margin-bottom: 2px;
  }
  #dlg_wrap {
    position: fixed;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    background: rgba(0, 0, 0, 0.72);
    z-index: 9999;
    text-align: center;
    padding-top: 140px;
    box-sizing: border-box;
  }
  #dlg_box {
    display: inline-block;
    width: 78%;
    max-width: 440px;
    background: #1c1c26;
    border: 2px solid #ef4444;
    border-radius: 18px;
    padding: 20px 22px;
    text-align: center;
  }
  #dlg_title {
    font-size: 20px;
    font-weight: bold;
    color: #f87171;
    margin-bottom: 8px;
  }
  #dlg_msg {
    font-size: 16px;
    color: #e2e8f0;
    margin-bottom: 18px;
    line-height: 1.4;
  }
  #dlg_ok {
    display: inline-block;
    background: #6366f1;
    color: #ffffff;
    font-size: 16px;
    font-weight: bold;
    padding: 10px 34px;
    border-radius: 12px;
    cursor: pointer;
  }
  .app_ico {
    width: 34px;
    height: 34px;
    display: block;
    margin: 0 auto 4px auto;
  }
  .app_lbl {
    display: block;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    padding: 0 4px;
  }
</style>
</head>
<body>
<canvas id="wave_cv" style="position:fixed;top:0;left:0;width:100%;height:100%;z-index:0;pointer-events:none;"></canvas>
<table class="shell">
  <tr>
    <td class="maincell">
      <div id="main_area">
        <div class="deck_row" id="row_stats" style="display:none;">
          <table class="row_tbl">
            <tr>
              <td class="card stat" onclick="cycleStat('cpu')">
                <span class="label" id="cpu_lbl">CPU Temp</span>
                <span class="val" id="cpu_val">--&deg;C</span>
                <span class="sub" id="cpu_sub">--% | --W</span>
              </td>
              <td class="col_gap stat_gap"></td>
              <td class="card stat" onclick="cycleStat('gpu')">
                <span class="label" id="gpu_lbl">GPU Temp</span>
                <span class="val gpu" id="gpu_val">--&deg;C</span>
                <span class="sub" id="gpu_sub">--% | --W</span>
              </td>
              <td class="col_gap stat_gap"></td>
              <td class="card stat" onclick="cycleStat('vram')">
                <span class="label" id="vram_lbl">VRAM Temp</span>
                <span class="val vram" id="vram_val">--&deg;C</span>
                <span class="sub" id="vram_sub">RAM --%</span>
              </td>
            </tr>
          </table>
        </div>
        <div class="deck_row" id="row_nowplay" style="display:none;">
          <div class="card nowplay" id="nowplay_card">
            <table class="np_layout">
              <tr>
                <td class="np_row_fit">
                  <table class="np_top">
                    <tr>
                      <td style="width:48px;">
                        <img id="thumb" src="" style="display:none;">
                      </td>
                      <td style="max-width:0; width:100%;">
                        <div id="song">Nothing Playing</div>
                        <div id="artist"></div>
                      </td>
                    </tr>
                  </table>
                </td>
              </tr>
              <tr>
                <td class="np_row_fit">
                  <div class="prog_wrap"><div id="prog_bar"></div></div>
                </td>
              </tr>
              <tr>
                <td class="np_row_stage">
                  <div class="np_stage">
                    <table class="np_float_tbl">
                      <tr>
                        <td style="vertical-align:middle; text-align:center;">
                          <div class="ctrl" onclick="hit('prev')">
                            <svg viewBox="0 0 24 24" fill="#e2e8f0"><path d="M6 6h2v12H6zm3.5 6l8.5 6V6z"/></svg>
                          </div>
                          <div class="ctrl primary" id="pp_btn" onclick="hit('play_pause')">
                            <svg id="icon_play" viewBox="0 0 24 24" fill="#ffffff"><path d="M8 5v14l11-7z"/></svg>
                            <svg id="icon_pause" viewBox="0 0 24 24" fill="#ffffff" style="display:none;"><path d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>
                          </div>
                          <div class="ctrl" onclick="hit('next')">
                            <svg viewBox="0 0 24 24" fill="#e2e8f0"><path d="M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z"/></svg>
                          </div>
                        </td>
                      </tr>
                    </table>
                  </div>
                </td>
              </tr>
            </table>
          </div>
        </div>
        <div class="deck_row" id="row_clock_pwr" style="display:none;">
          <button class="clk_pwr_btn" id="clk_btn_shutdown" type="button" onclick="clkPowerOff(event)">Power Off PC</button>
          <button class="clk_wake_btn" id="clk_btn_wake" type="button" onclick="clkWakePc(event)" style="display:none;">Power On PC</button>
        </div>
        <div class="deck_row" id="row_clock_main" style="display:none;">
          <div class="card clk_wrap" id="clk_card">
            <div class="clk_ver_bar" id="clk_ver_bar"></div>
            <div class="clk_apk_bar" id="clk_apk_bar" style="display:none;">
              <a class="clk_apk_btn" id="clk_apk_btn" href="/download/startdeck.apk" onclick="if(event.stopPropagation)event.stopPropagation();">Download Android App</a>
            </div>
            <div class="clock_box" onclick="goHomeTab()">
              <div id="clk_analog_wrap" style="display:none;">
                <svg id="clk_analog_svg" viewBox="0 0 200 200" style="width:190px;height:190px;display:block;margin:0 auto 8px auto;">
                  <circle cx="100" cy="100" r="92" fill="#141622" stroke="#2c3148" stroke-width="4"/>
                  <line x1="100" y1="14" x2="100" y2="24" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
                  <line x1="100" y1="176" x2="100" y2="186" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
                  <line x1="14" y1="100" x2="24" y2="100" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
                  <line x1="176" y1="100" x2="186" y2="100" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
                  <line x1="143" y1="25" x2="139" y2="32" stroke="#475569" stroke-width="2" stroke-linecap="round"/>
                  <line x1="175" y1="57" x2="168" y2="61" stroke="#475569" stroke-width="2" stroke-linecap="round"/>
                  <line x1="175" y1="143" x2="168" y2="139" stroke="#475569" stroke-width="2" stroke-linecap="round"/>
                  <line x1="143" y1="175" x2="139" y2="168" stroke="#475569" stroke-width="2" stroke-linecap="round"/>
                  <line x1="57" y1="175" x2="61" y2="168" stroke="#475569" stroke-width="2" stroke-linecap="round"/>
                  <line x1="25" y1="143" x2="32" y2="139" stroke="#475569" stroke-width="2" stroke-linecap="round"/>
                  <line x1="25" y1="57" x2="32" y2="61" stroke="#475569" stroke-width="2" stroke-linecap="round"/>
                  <line x1="57" y1="25" x2="61" y2="32" stroke="#475569" stroke-width="2" stroke-linecap="round"/>
                  <line id="ana_hr" x1="100" y1="100" x2="100" y2="52" stroke="#f8fafc" stroke-width="6" stroke-linecap="round"/>
                  <line id="ana_min" x1="100" y1="100" x2="100" y2="30" stroke="#cbd5e1" stroke-width="4" stroke-linecap="round"/>
                  <line id="ana_sec" x1="100" y1="108" x2="100" y2="24" stroke="#6366f1" stroke-width="2" stroke-linecap="round"/>
                  <circle cx="100" cy="100" r="5" fill="#6366f1"/>
                </svg>
              </div>
              <div id="clk_time">00:00</div>
              <div id="clk_date">--</div>
              <div id="clk_weather" style="font-size:17px; color:#38bdf8; margin-top:6px;"></div>
              <div id="clk_temps">CPU --&deg;C &bull; GPU --&deg;C &bull; VRAM --&deg;C</div>
            </div>
          </div>
        </div>
        <div class="deck_row" id="row_clock_play" style="display:none;">
          <div class="card nowplay" id="clk_play_card">
            <table class="player">
              <tr>
                <td style="max-width:0; width:100%;">
                  <div id="clk_song" style="font-size:18px; font-weight:bold; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">Nothing Playing</div>
                  <div id="clk_artist" style="font-size:13px; color:#94a3b8; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;"></div>
                </td>
                <td style="white-space:nowrap; text-align:right; width:116px;">
                  <div class="ctrl primary" onclick="hit('play_pause')">
                    <svg id="clk_play" viewBox="0 0 24 24" fill="#ffffff"><path d="M8 5v14l11-7z"/></svg>
                    <svg id="clk_pause" viewBox="0 0 24 24" fill="#ffffff" style="display:none;"><path d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>
                  </div>
                </td>
              </tr>
            </table>
          </div>
        </div>
        <div id="dyn_rows"></div>
      </div>
    </td>
  </tr>
  <tr>
    <td class="navcell">
      <div class="nav_wrap">
        <table class="nav">
          <tr id="nav_row"></tr>
        </table>
      </div>
    </td>
  </tr>
</table>
<div id="dlg_wrap" style="display:none;" onclick="closeDialog()">
  <div id="dlg_box" onclick="event.stopPropagation()">
    <div id="dlg_title">Notice</div>
    <div id="dlg_msg"></div>
    <div id="dlg_ok" onclick="closeDialog()">OK</div>
  </div>
</div>
<script>
var lastBoot = "";
var lastThumbRev = -1;
var lastConfigRev = -1;
var statusBusy = false;
var latestData = null;
var layoutCfg = null;
var optimisticUntil = 0;
var optimisticTarget = null;
var lastPlaying = false;
var lastAccent = "#6366f1";
var audioBusy = false;
var currentTab = "home";
var tabBeforeOffline = "home";
var failCount = 0;
var isOffline = false;
var statusTimer = null;
var pcInfo = null;
var shutdownArmed = false;
var shutdownTimer = null;

var statMode = {cpu: 0, gpu: 0, vram: 0};
var pomoSecs = 25 * 60;
var pomoRun = false;

var SVG_PATHS = {
  vol_down: "M18.5 12c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM5 9v6h4l5 5V4L9 9H5z",
  mute: "M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51C20.63 14.91 21 13.5 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06c1.38-.31 2.63-.95 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z",
  vol_up: "M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z",
  prev: "M6 6h2v12H6zm3.5 6l8.5 6V6z",
  play_pause: "M8 5v14l11-7z",
  next: "M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z",
  scene: "M4 6h16v2H4zm0 5h16v2H4zm0 5h16v2H4z",
  reload: "M17.65 6.35A7.958 7.958 0 0012 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0112 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z",
  cmd_palette: "M15.5 14h-.79l-.28-.27A6.471 6.471 0 0016 9.5 6.5 6.5 0 109.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z",
  toggle_term: "M20 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 14H4V8h16v10zM6 10l4 3-4 3v-6zm6 5h6v2h-6v-2z",
  format_doc: "M3 21h18v-2H3v2zm0-4h12v-2H3v2zm0-4h18v-2H3v2zm0-4h12V7H3v2zm0-6v2h18V3H3z",
  clip: "M17 10.5V7c0-.55-.45-1-1-1H4c-.55 0-1 .45-1 1v10c0 .55.45 1 1 1h12c.55 0 1-.45 1-1v-3.5l4 4v-11l-4 4z",
  discord_mute: "M12 14c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3zm5.3-3c0 3-2.54 5.1-5.3 5.1S6.7 14 6.7 11H5c0 3.41 2.72 6.23 6 6.72V21h2v-3.28c3.28-.48 6-3.3 6-6.72h-1.7z",
  discord_deafen: "M12 1c-4.97 0-9 4.03-9 9v7c0 1.66 1.34 3 3 3h3v-8H5v-2c0-3.87 3.13-7 7-7s7 3.13 7 7v2h-4v8h3c1.66 0 3-1.34 3-3v-7c0-4.97-4.03-9-9-9z",
  game_bar: "M21 6H3c-1.1 0-2 .9-2 2v8c0 1.1.9 2 2 2h18c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2zm-10 7H8v3H6v-3H3v-2h3V8h2v3h3v2zm4.5 2c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5zm4-3c-.83 0-1.5-.67-1.5-1.5S18.67 9 19.5 9s1.5.67 1.5 1.5-.67 1.5-1.5 1.5z",
  nv_overlay: "M12 4.5C7 4.5 2.73 7.61 1 12c1.73 4.39 6 7.5 11 7.5s9.27-3.11 11-7.5c-1.73-4.39-6-7.5-11-7.5zM12 17c-2.76 0-5-2.24-5-5s2.24-5 5-5 5 2.24 5 5-2.24 5-5 5zm0-8c-1.66 0-3 1.34-3 3s1.34 3 3 3 3-1.34 3-3-1.34-3-3-3z",
  perf_overlay: "M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zM9 17H7v-7h2v7zm4 0h-2V7h2v10zm4 0h-2v-4h2v4z",
  lock: "M18 8h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm-6 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zm3.1-9H8.9V6c0-1.71 1.39-3.1 3.1-3.1 1.71 0 3.1 1.39 3.1 3.1v2z",
  display_off: "M21 3H3c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h5v2h8v-2h5c1.1 0 1.99-.9 1.99-2L23 5c0-1.1-.9-2-2-2zm0 14H3V5h18v12z",
  snip: "M9.64 7.64c.23-.5.36-1.05.36-1.64 0-2.21-1.79-4-4-4S2 3.79 2 6s1.79 4 4 4c.59 0 1.14-.13 1.64-.36L10 12l-2.36 2.36C7.14 14.13 6.59 14 6 14c-2.21 0-4 1.79-4 4s1.79 4 4 4 4-1.79 4-4c0-.59-.13-1.14-.36-1.64L12 14l7 7h3v-1L9.64 7.64z",
  task_mgr: "M3 13h2v-2H3v2zm0 4h2v-2H3v2zm0-8h2V7H3v2zm4 4h14v-2H7v2zm0 4h14v-2H7v2zM7 7v2h14V7H7z",
  show_desktop: "M21 2H3c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h7v2H8v2h8v-2h-2v-2h7c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm0 14H3V4h18v12z",
  hotkey: "M20 5H4c-1.1 0-1.99.9-1.99 2L2 17c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V7c0-1.1-.9-2-2-2zm-9 3h2v2h-2V8zm0 3h2v2h-2v-2zM8 8h2v2H8V8zm0 3h2v2H8v-2zm-1 2H5v-2h2v2zm0-3H5V8h2v2zm9 7H8v-2h8v2zm0-4h-2v-2h2v2zm0-3h-2V8h2v2zm3 3h-2v-2h2v2zm0-3h-2V8h2v2z",
  app: "M4 8h4V4H4v4zm6 12h4v-4h-4v4zm-6 0h4v-4H4v4zm0-6h4v-4H4v4zm6 0h4v-4h-4v4zm6-10v4h4V4h-4zm-6 4h4V4h-4v4zm6 6h4v-4h-4v4zm0 6h4v-4h-4v4z"
};

function pad2(n) { return (n < 10 ? "0" : "") + n; }

function hexTint(hex) {
  if (!hex || hex.length !== 7 || hex.charAt(0) !== "#") return "#1a1a22";
  var r = parseInt(hex.substr(1, 2), 16);
  var g = parseInt(hex.substr(3, 2), 16);
  var b = parseInt(hex.substr(5, 2), 16);
  if (isNaN(r) || isNaN(g) || isNaN(b)) return "#1a1a22";
  r = Math.min(255, Math.floor(r * 0.14 + 18));
  g = Math.min(255, Math.floor(g * 0.14 + 18));
  b = Math.min(255, Math.floor(b * 0.14 + 24));
  return "rgba(" + r + "," + g + "," + b + ",0.78)";
}

function getTabObj(id) {
  if (!layoutCfg || !layoutCfg.tabs) return null;
  for (var i = 0; i < layoutCfg.tabs.length; i++) {
    if (layoutCfg.tabs[i].id === id) return layoutCfg.tabs[i];
  }
  return layoutCfg.tabs[0] || null;
}

function goHomeTab() {
  if (layoutCfg && layoutCfg.tabs && layoutCfg.tabs.length) {
    setTab(layoutCfg.tabs[0].id);
  }
}

function setTab(id, skipSave) {
  if (id === "__screensaver__" || id === "clock") {
    currentTab = "__screensaver__";
    if (!skipSave) {
      try { localStorage.setItem("deck_tab", currentTab); } catch (e) {}
    }
    renderActiveTab();
    return;
  }
  var tab = getTabObj(id);
  if (!tab) return;
  currentTab = tab.id;
  if (!skipSave) {
    try { localStorage.setItem("deck_tab", currentTab); } catch (e) {}
  }
  renderActiveTab();
}

function makeSvg(iconKey, fillColor) {
  var p = SVG_PATHS[iconKey] || SVG_PATHS.app;
  return '<svg viewBox="0 0 24 24" fill="' + (fillColor || "#e2e8f0") + '"><path d="' + p + '"/></svg>';
}

function renderNav() {
  var navRow = document.getElementById("nav_row");
  if (!navRow || !layoutCfg) return;
  navRow.innerHTML = "";
  var sv = layoutCfg.screensaver || {};
  if (sv.show_clock_tab !== false) {
    var ctd = document.createElement("td");
    ctd.className = (currentTab === "__screensaver__") ? "tab active" : "tab";
    ctd.id = "tab-__screensaver__";
    ctd.textContent = "Clock";
    ctd.onclick = function() { setTab("__screensaver__"); };
    navRow.appendChild(ctd);
  }
  for (var i = 0; i < layoutCfg.tabs.length; i++) {
    var t = layoutCfg.tabs[i];
    var td = document.createElement("td");
    td.className = (t.id === currentTab) ? "tab active" : "tab";
    td.id = "tab-" + t.id;
    td.textContent = t.name;
    td.onclick = (function(tid) { return function() { setTab(tid); }; })(t.id);
    navRow.appendChild(td);
  }
}

var activeRows = [];

function layoutRows() {
  var area = document.getElementById("main_area");
  var H = area ? area.clientHeight : 0;
  if (H <= 0) return;
  var sp = (layoutCfg && layoutCfg.spacing) ? layoutCfg.spacing : 8;
  if (currentTab === "__screensaver__") {
    var sv = (layoutCfg && layoutCfg.screensaver) || {};
    var cpwr = document.getElementById("row_clock_pwr");
    var cm = document.getElementById("row_clock_main");
    var cp = document.getElementById("row_clock_play");
    var remH = H;
    if (cpwr && cpwr.style.display !== "none") {
      var navEl = document.getElementById("nav_row");
      var pwrH = (navEl && navEl.offsetHeight > 36) ? navEl.offsetHeight : Math.max(48, Math.floor(H * 0.12));
      cpwr.style.height = pwrH + "px";
      cpwr.style.marginBottom = sp + "px";
      remH = Math.max(0, H - pwrH - sp);
    }
    if (sv.show_player !== false) {
      var playH = Math.floor((remH - sp) * 0.24);
      var mainH = Math.max(0, remH - sp - playH);
      cm.style.height = mainH + "px";
      cm.style.marginBottom = sp + "px";
      cp.style.height = playH + "px";
      cp.style.marginBottom = "0px";
    } else {
      cm.style.height = remH + "px";
      cm.style.marginBottom = "0px";
    }
    return;
  }
  var k = activeRows.length;
  if (k === 0) return;
  var totalFlex = 0;
  for (var i = 0; i < k; i++) totalFlex += activeRows[i].flex;
  if (totalFlex < 1) totalFlex = 1;
  var availH = Math.max(0, H - (k - 1) * sp);
  var used = 0;
  for (var j = 0; j < k; j++) {
    var rh = (j === k - 1) ? Math.max(0, availH - used) : Math.floor(availH * activeRows[j].flex / totalFlex);
    used += rh;
    activeRows[j].el.style.height = rh + "px";
    activeRows[j].el.style.marginBottom = (j < k - 1 ? sp : 0) + "px";
  }
}

window.onresize = function() { layoutRows(); };

function renderActiveTab() {
  if (!layoutCfg) return;
  var isSv = (currentTab === "__screensaver__");
  var tab = isSv ? null : getTabObj(currentTab);
  if (!isSv && !tab) return;
  if (!isSv) currentTab = tab.id;
  renderNav();

  var sp = layoutCfg.spacing || 8;
  var rad = (layoutCfg.radius || 16) + "px";
  var cols = isSv ? 3 : (tab.cols || 3);

  var statCells = document.getElementById("row_stats").getElementsByTagName("td");
  for (var s = 0; s < statCells.length; s++) {
    if (statCells[s].className.indexOf("stat_gap") !== -1) {
      statCells[s].style.width = sp + "px";
    } else {
      statCells[s].style.borderRadius = rad;
    }
  }
  document.getElementById("nowplay_card").style.borderRadius = rad;
  document.getElementById("clk_card").style.borderRadius = rad;
  document.getElementById("clk_play_card").style.borderRadius = rad;
  document.getElementById("clk_btn_shutdown").style.borderRadius = rad;
  document.getElementById("clk_btn_wake").style.borderRadius = rad;

  var rStats = document.getElementById("row_stats");
  var rNow = document.getElementById("row_nowplay");
  var sv = layoutCfg.screensaver || {};
  rStats.style.display = (!isSv && tab.show_stats) ? "block" : "none";
  rNow.style.display = (!isSv && tab.show_now_playing) ? "block" : "none";
  if (!isSv) document.getElementById("row_clock_pwr").style.display = "none";
  document.getElementById("row_clock_main").style.display = isSv ? "block" : "none";
  document.getElementById("row_clock_play").style.display = (isSv && sv.show_player !== false) ? "block" : "none";

  var dyn = document.getElementById("dyn_rows");
  dyn.innerHTML = "";
  activeRows = [];
  if (isSv) {
    var isAna = (sv.style === "analog");
    document.getElementById("clk_analog_wrap").style.display = isAna ? "block" : "none";
    document.getElementById("clk_time").style.display = isAna ? "none" : "block";
    document.getElementById("clk_weather").style.display = (sv.show_widgets !== false && !isOffline) ? "block" : "none";
    document.getElementById("clk_temps").style.display = (sv.show_widgets !== false || isOffline) ? "inline-block" : "none";
    updateClockBars();
    tickClockAndPomo();
    layoutRows();
    setTimeout(layoutRows, 60);
    return;
  }

  var tiles = tab.tiles || [];
  var minCells = (tab.rows && tab.rows > 0) ? (tab.rows * cols) : 0;
  var total = Math.max(tiles.length, minCells);
  var rowCount = (total > 0) ? Math.ceil(total / cols) : 0;

  function getFlex(v) {
    var n = parseInt(v, 10);
    if (isNaN(n) || n < 1) return 1;
    return n > 8 ? 8 : n;
  }

  var fStats = tab.show_stats ? getFlex(tab.stats_flex) : 0;
  var fNow = tab.show_now_playing ? getFlex(tab.nowplay_flex) : 0;
  var tileFlexes = [];
  for (var rf = 0; rf < rowCount; rf++) {
    tileFlexes.push(getFlex(tab.row_flex && tab.row_flex[rf]));
  }

  if (tab.show_stats) activeRows.push({el: rStats, flex: fStats});
  if (tab.show_now_playing) activeRows.push({el: rNow, flex: fNow});

  for (var r = 0; r < rowCount; r++) {
    var rowDiv = document.createElement("div");
    rowDiv.className = "deck_row";
    var tbl = document.createElement("table");
    tbl.className = "row_tbl";
    var tbody = document.createElement("tbody");
    var tr = document.createElement("tr");
    for (var c = 0; c < cols; c++) {
      if (c > 0) {
        var gapTd = document.createElement("td");
        gapTd.className = "col_gap";
        gapTd.style.width = sp + "px";
        tr.appendChild(gapTd);
      }
      var idx = r * cols + c;
      var tile = (idx < tiles.length) ? tiles[idx] : null;
      var td = document.createElement("td");
      td.style.borderRadius = rad;
      if (!tile || tile.type === "spacer") {
        td.className = "card";
        td.style.background = "transparent";
        td.style.border = "1px dashed #20202c";
        tr.appendChild(td);
        continue;
      }
      td.className = "card btn";
      td.id = "tile_" + tile.id;
      var col = tile.color || "#6366f1";
      td.style.borderColor = col;
      td.style.backgroundColor = hexTint(col);

      if (tile.type === "app") {
        if (tile.has_icon && tile.icon_id) {
          var im = document.createElement("img");
          im.className = "app_ico";
          im.src = "/app_icon/" + tile.icon_id;
          td.appendChild(im);
        } else {
          td.innerHTML = makeSvg("app", col);
        }
        var spn = document.createElement("span");
        spn.className = "app_lbl";
        spn.id = "lbl_" + tile.id;
        spn.textContent = tile.label || "App";
        td.appendChild(spn);
        if (tile.confirm) {
          (function(tid, lblTxt, bCol) {
            td.onclick = function() { confirmTile(tid, lblTxt, bCol); };
          })(tile.id, tile.label || "App", col);
        } else {
          (function(tid) {
            td.onclick = function() { hitTile(tid); };
          })(tile.id);
        }
      } else if (tile.type === "pomo") {
        td.onclick = function() { togglePomo(); };
        var pBig = document.createElement("span");
        pBig.className = "pomo_big";
        pBig.id = "pomo_time";
        var pm = Math.floor(pomoSecs / 60);
        var ps = pomoSecs % 60;
        pBig.textContent = pad2(pm) + ":" + pad2(ps);
        var pLbl = document.createElement("span");
        pLbl.id = "pomo_lbl";
        pLbl.textContent = pomoRun ? "Pause Timer" : (tile.label || "Pomodoro Start");
        td.appendChild(pBig);
        td.appendChild(pLbl);
      } else if (tile.type === "pomo_reset") {
        td.onclick = function() { resetPomo(); };
        td.innerHTML = makeSvg(tile.icon || "reload", col);
        var rLbl = document.createElement("span");
        rLbl.className = "app_lbl";
        rLbl.textContent = tile.label || "Reset Timer";
        td.appendChild(rLbl);
      } else {
        var iconKey = tile.icon || tile.cmd || (tile.type === "hotkey" ? "hotkey" : "app");
        td.innerHTML = makeSvg(iconKey, col);
        var tLbl = document.createElement("span");
        tLbl.className = "app_lbl";
        tLbl.id = "lbl_" + tile.id;
        tLbl.textContent = tile.label || "Button";
        td.appendChild(tLbl);
        if (tile.type === "system" && tile.cmd === "reload") {
          td.onclick = function() { location.reload(); };
        } else if (tile.confirm) {
          (function(tid, lblTxt, bCol) {
            td.onclick = function() { confirmTile(tid, lblTxt, bCol); };
          })(tile.id, tile.label || "Confirm", col);
        } else {
          (function(tid) {
            td.onclick = function() { hitTile(tid); };
          })(tile.id);
        }
      }
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
    tbl.appendChild(tbody);
    rowDiv.appendChild(tbl);
    dyn.appendChild(rowDiv);
    activeRows.push({el: rowDiv, flex: tileFlexes[r]});
  }
  layoutRows();
  setTimeout(layoutRows, 60);
}

function isApkCapableAndroid() {
  if (window.StartDeckNative) return false;
  var ua = (navigator && navigator.userAgent) ? navigator.userAgent : "";
  if (ua.indexOf("Android") === -1) return false;
  if (ua.indexOf("PlayBook") !== -1 || ua.indexOf("BlackBerry") !== -1 || ua.indexOf("BB10") !== -1 || ua.indexOf("CrOS") !== -1) {
    return false;
  }
  var m = ua.match(/Android\\s+(\\d+)/i);
  if (m && parseInt(m[1], 10) < 7) return false;
  return true;
}

function updateClockBars() {
  var apkBar = document.getElementById("clk_apk_bar");
  var verBar = document.getElementById("clk_ver_bar");
  var pwrRow = document.getElementById("row_clock_pwr");
  var shutBtn = document.getElementById("clk_btn_shutdown");
  var wakeBtn = document.getElementById("clk_btn_wake");
  var canWake = isOffline && !!(window.StartDeckNative && window.StartDeckNative.wakePc);
  if (verBar) {
    if (window.StartDeckNative && window.StartDeckNative.getVersionCode) {
      var appVer = (window.StartDeckNative.getVersionName) ? window.StartDeckNative.getVersionName() : "";
      var appCode = window.StartDeckNative.getVersionCode();
      var pcPart = isOffline ? "PC Offline" : ("PC v" + ((pcInfo && pcInfo.apk_version) ? pcInfo.apk_version : "?"));
      verBar.textContent = "App " + (appVer ? ("v" + appVer + " ") : "") + "(" + appCode + ") \u2022 " + pcPart;
    } else {
      verBar.textContent = (pcInfo && pcInfo.apk_version) ? ("StartDeck v" + pcInfo.apk_version) : "";
    }
  }
  if (apkBar) {
    var inAppUpd = !isOffline && pcInfo && pcInfo.apk_available && window.StartDeckNative && window.StartDeckNative.getVersionCode && pcInfo.apk_version_code > window.StartDeckNative.getVersionCode();
    var showApk = !isOffline && pcInfo && pcInfo.apk_available && (inAppUpd || isApkCapableAndroid());
    var apkBtn = document.getElementById("clk_apk_btn");
    if (apkBtn) {
      if (inAppUpd) {
        apkBtn.textContent = "Update Android App (v" + (pcInfo.apk_version || "") + ")";
        apkBtn.href = "#";
        apkBtn.onclick = function(ev) {
          if (ev && ev.stopPropagation) ev.stopPropagation();
          if (window.StartDeckNative && window.StartDeckNative.triggerAppUpdate) {
            window.StartDeckNative.triggerAppUpdate(location.protocol + "//" + location.host + "/download/startdeck.apk");
          }
          return false;
        };
      } else {
        apkBtn.textContent = "Download Android App";
        apkBtn.href = "/download/startdeck.apk";
        apkBtn.onclick = function(ev) {
          if (ev && ev.stopPropagation) ev.stopPropagation();
        };
      }
    }
    apkBar.style.display = showApk ? "block" : "none";
  }
  if (pwrRow) {
    var showPwrRow = (currentTab === "__screensaver__") && (!isOffline || canWake);
    pwrRow.style.display = showPwrRow ? "block" : "none";
  }
  if (shutBtn) {
    shutBtn.style.display = isOffline ? "none" : "block";
  }
  if (wakeBtn) {
    wakeBtn.style.display = canWake ? "block" : "none";
  }
  if (currentTab === "__screensaver__") {
    layoutRows();
  }
}

function clkPowerOff(ev) {
  if (ev && ev.stopPropagation) ev.stopPropagation();
  var btn = document.getElementById("clk_btn_shutdown");
  if (shutdownArmed) {
    shutdownArmed = false;
    if (shutdownTimer) {
      clearTimeout(shutdownTimer);
      shutdownTimer = null;
    }
    if (btn) {
      btn.textContent = "Powering Off...";
      btn.className = "clk_pwr_btn";
    }
    hit("shutdown");
    return;
  }
  shutdownArmed = true;
  if (btn) {
    btn.textContent = "Tap again to Power Off";
    btn.className = "clk_pwr_btn armed";
  }
  shutdownTimer = setTimeout(function() {
    shutdownArmed = false;
    shutdownTimer = null;
    var b2 = document.getElementById("clk_btn_shutdown");
    if (b2) {
      b2.textContent = "Power Off PC";
      b2.className = "clk_pwr_btn";
    }
  }, 3000);
}

function clkWakePc(ev) {
  if (ev && ev.stopPropagation) ev.stopPropagation();
  if (window.StartDeckNative && window.StartDeckNative.wakePc) {
    var ok = window.StartDeckNative.wakePc((pcInfo && pcInfo.mac) ? pcInfo.mac : "");
    showDialog("Wake PC", ok ? "Wake-on-LAN magic packet sent!" : "MAC address unavailable.");
  }
}

function fetchLayout() {
  var x = new XMLHttpRequest();
  x.onreadystatechange = function() {
    if (x.readyState === 4 && x.status === 200) {
      try {
        var d = JSON.parse(x.responseText);
        if (d && d.tabs) {
          layoutCfg = d;
          pcInfo = d.pc_info || null;
          if (pcInfo && window.StartDeckNative && window.StartDeckNative.savePcInfo) {
            try {
              window.StartDeckNative.savePcInfo(
                pcInfo.ip || "",
                pcInfo.port || 8080,
                pcInfo.mac || "",
                pcInfo.host || ""
              );
              if (pcInfo.apk_available && pcInfo.apk_version_code && window.StartDeckNative.checkAppUpdate) {
                window.StartDeckNative.checkAppUpdate(
                  pcInfo.apk_version_code,
                  location.protocol + "//" + location.host + "/download/startdeck.apk"
                );
              }
            } catch (e2) {}
          }
          renderActiveTab();
          updateClockBars();
        }
      } catch (e) {}
    }
  };
  x.open("GET", "/layout?t=" + new Date().getTime(), true);
  x.send();
}

function cycleStat(which) {
  statMode[which] = (statMode[which] + 1) % 3;
  if (latestData) renderStats(latestData.stats);
}

function tempClass(baseCls, valStr) {
  var n = parseFloat(valStr);
  if (!isNaN(n)) {
    if (n >= 83) return "val hot";
    if (n >= 70) return "val warn";
  }
  return baseCls;
}

function renderStats(s) {
  if (!s) return;
  var cm = statMode.cpu;
  var cl = document.getElementById("cpu_lbl");
  var cv = document.getElementById("cpu_val");
  var cs = document.getElementById("cpu_sub");
  if (cm === 0) {
    cl.textContent = "CPU Temp";
    cv.textContent = s.cpu.temp + "\u00B0C";
    cv.className = tempClass("val", s.cpu.temp);
    cs.textContent = s.cpu.load + "% | " + s.cpu.power + "W";
  } else if (cm === 1) {
    cl.textContent = "CPU Load";
    cv.textContent = s.cpu.load + "%";
    cv.className = "val";
    cs.textContent = s.cpu.temp + "\u00B0C | " + s.cpu.power + "W";
  } else {
    cl.textContent = "CPU Power";
    cv.textContent = s.cpu.power + "W";
    cv.className = "val";
    cs.textContent = s.cpu.temp + "\u00B0C | " + s.cpu.load + "%";
  }

  var gm = statMode.gpu;
  var gl = document.getElementById("gpu_lbl");
  var gv = document.getElementById("gpu_val");
  var gs = document.getElementById("gpu_sub");
  if (gm === 0) {
    gl.textContent = "GPU Temp";
    gv.textContent = s.gpu.temp + "\u00B0C";
    gv.className = tempClass("val gpu", s.gpu.temp);
    gs.textContent = s.gpu.load + "% | " + s.gpu.power + "W";
  } else if (gm === 1) {
    gl.textContent = "GPU Load";
    gv.textContent = s.gpu.load + "%";
    gv.className = "val gpu";
    gs.textContent = s.gpu.temp + "\u00B0C | " + s.gpu.fan + " RPM";
  } else {
    gl.textContent = "GPU Power";
    gv.textContent = s.gpu.power + "W";
    gv.className = "val gpu";
    gs.textContent = s.gpu.temp + "\u00B0C | " + s.gpu.load + "%";
  }

  var vm = statMode.vram;
  var vl = document.getElementById("vram_lbl");
  var vv = document.getElementById("vram_val");
  var vs = document.getElementById("vram_sub");
  if (vm === 0) {
    vl.textContent = "VRAM Temp";
    vv.textContent = s.vram.temp + "\u00B0C";
    vv.className = tempClass("val vram", s.vram.temp);
    vs.textContent = "RAM " + s.ram.load + "% (" + s.ram.used_gb + "G)";
  } else if (vm === 1) {
    vl.textContent = "RAM Usage";
    vv.textContent = s.ram.load + "%";
    vv.className = "val vram";
    vs.textContent = s.ram.used_gb + " GB | VRAM " + s.vram.temp + "\u00B0C";
  } else {
    vl.textContent = "VRAM Load";
    vv.textContent = s.vram.load + "%";
    vv.className = "val vram";
    vs.textContent = s.vram.temp + "\u00B0C | RAM " + s.ram.load + "%";
  }

  document.getElementById("clk_temps").textContent =
    "CPU " + s.cpu.temp + "\u00B0C  \u2022  GPU " + s.gpu.temp + "\u00B0C  \u2022  VRAM " + s.vram.temp + "\u00B0C";
}

function togglePomo() {
  pomoRun = !pomoRun;
  var el = document.getElementById("pomo_lbl");
  if (el) el.textContent = pomoRun ? "Pause Timer" : "Resume Timer";
}

function resetPomo() {
  pomoRun = false;
  pomoSecs = 25 * 60;
  var pt = document.getElementById("pomo_time");
  var pl = document.getElementById("pomo_lbl");
  if (pt) pt.textContent = "25:00";
  if (pl) pl.textContent = "Pomodoro Start";
}

function tickClockAndPomo() {
  var now = new Date();
  var sv = (layoutCfg && layoutCfg.screensaver) || {};
  var h = now.getHours();
  var m = now.getMinutes();
  var s = now.getSeconds();
  var timeStr = "";
  if (sv.hour24 === false) {
    var ampm = h >= 12 ? "PM" : "AM";
    var h12 = h % 12;
    if (h12 === 0) h12 = 12;
    timeStr = h12 + ":" + pad2(m) + (sv.show_seconds ? (":" + pad2(s)) : "") + " " + ampm;
  } else {
    timeStr = pad2(h) + ":" + pad2(m) + (sv.show_seconds ? (":" + pad2(s)) : "");
  }
  document.getElementById("clk_time").textContent = timeStr;
  var days = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"];
  var mons = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  document.getElementById("clk_date").textContent =
    days[now.getDay()] + ", " + mons[now.getMonth()] + " " + now.getDate() + " " + now.getFullYear();

  var hrEl = document.getElementById("ana_hr");
  var minEl = document.getElementById("ana_min");
  var secEl = document.getElementById("ana_sec");
  if (hrEl && minEl && secEl) {
    var hrDeg = ((h % 12) + m / 60) * 30;
    var minDeg = (m + s / 60) * 6;
    var secDeg = s * 6;
    hrEl.setAttribute("transform", "rotate(" + hrDeg.toFixed(1) + " 100 100)");
    minEl.setAttribute("transform", "rotate(" + minDeg.toFixed(1) + " 100 100)");
    secEl.setAttribute("transform", "rotate(" + secDeg.toFixed(1) + " 100 100)");
    secEl.style.display = sv.show_seconds ? "" : "none";
  }

  if (pomoRun && pomoSecs > 0) {
    pomoSecs--;
    var m = Math.floor(pomoSecs / 60);
    var s = pomoSecs % 60;
    var pt = document.getElementById("pomo_time");
    if (pt) pt.textContent = pad2(m) + ":" + pad2(s);
    if (pomoSecs === 0) {
      pomoRun = false;
      var pl = document.getElementById("pomo_lbl");
      if (pl) pl.textContent = "Done! Tap Reset";
    }
  }
}

function applyPlayIcons(isPlaying) {
  document.getElementById("icon_play").style.display = isPlaying ? "none" : "block";
  document.getElementById("icon_pause").style.display = isPlaying ? "block" : "none";
  document.getElementById("clk_play").style.display = isPlaying ? "none" : "block";
  document.getElementById("clk_pause").style.display = isPlaying ? "block" : "none";
}

function showDialog(title, msg) {
  document.getElementById("dlg_title").textContent = title;
  document.getElementById("dlg_msg").textContent = msg;
  document.getElementById("dlg_wrap").style.display = "block";
}

function closeDialog() {
  document.getElementById("dlg_wrap").style.display = "none";
}

var confirmTimers = {};
var confirmArmed = {};

function confirmTile(tileId, origText, origCol) {
  var lbl = document.getElementById("lbl_" + tileId);
  var btn = document.getElementById("tile_" + tileId);
  if (confirmArmed[tileId]) {
    confirmArmed[tileId] = false;
    if (confirmTimers[tileId]) {
      clearTimeout(confirmTimers[tileId]);
      confirmTimers[tileId] = null;
    }
    if (lbl) lbl.textContent = origText;
    if (btn) btn.style.borderColor = origCol;
    hitTile(tileId);
    return;
  }
  confirmArmed[tileId] = true;
  if (lbl) lbl.textContent = "Tap again";
  if (btn) btn.style.borderColor = "#fbbf24";
  confirmTimers[tileId] = setTimeout(function() {
    confirmArmed[tileId] = false;
    confirmTimers[tileId] = null;
    var l2 = document.getElementById("lbl_" + tileId);
    var b2 = document.getElementById("tile_" + tileId);
    if (l2) l2.textContent = origText;
    if (b2) b2.style.borderColor = origCol;
  }, 3000);
}

var lastHitMs = {};

function hitTile(tileId) {
  var now = new Date().getTime();
  if (lastHitMs[tileId] && (now - lastHitMs[tileId] < 600)) return;
  lastHitMs[tileId] = now;

  var el = document.getElementById("tile_" + tileId);
  if (el) {
    el.style.opacity = "0.55";
    setTimeout(function() { var e2 = document.getElementById("tile_" + tileId); if (e2) e2.style.opacity = "1"; }, 300);
  }
  var x = new XMLHttpRequest();
  x.onreadystatechange = function() {
    if (x.readyState === 4) {
      try {
        var r = JSON.parse(x.responseText);
        if (r && r.ok === false && r.error) {
          showDialog("Notice", r.error);
        }
      } catch (e) {}
    }
  };
  x.open("POST", "/tile/" + tileId + "?t=" + now, true);
  x.send();
}

function hit(cmd) {
  var now = new Date().getTime();
  var cd = (cmd === "vol_up" || cmd === "vol_down") ? 120 : 250;
  if (lastHitMs[cmd] && (now - lastHitMs[cmd] < cd)) return;
  lastHitMs[cmd] = now;

  if (cmd === "play_pause") {
    lastPlaying = !lastPlaying;
    optimisticTarget = lastPlaying;
    optimisticUntil = now + 1500;
    applyPlayIcons(lastPlaying);
  }
  var x = new XMLHttpRequest();
  x.open("POST", "/cmd/" + cmd + "?t=" + now, true);
  x.send();
  if (cmd === "play_pause" || cmd === "next" || cmd === "prev") {
    setTimeout(updateStatus, 250);
    setTimeout(updateStatus, 700);
  }
}

function scheduleStatus(ms) {
  if (statusTimer) {
    clearTimeout(statusTimer);
    statusTimer = null;
  }
  statusTimer = setTimeout(updateStatus, ms);
}

var wakeLockObj = null;

function requestWakeLock() {
  try {
    if (window.StartDeckNative && window.StartDeckNative.setKeepScreenOn) {
      window.StartDeckNative.setKeepScreenOn(!isOffline);
    }
  } catch (e0) {}
  try {
    if (navigator && navigator.wakeLock && navigator.wakeLock.request && !isOffline && !wakeLockObj) {
      navigator.wakeLock.request("screen").then(function(lock) {
        wakeLockObj = lock;
        if (lock && lock.addEventListener) {
          lock.addEventListener("release", function() { wakeLockObj = null; });
        }
      }, function() {});
    }
  } catch (e) {}
}

function releaseWakeLock() {
  try {
    if (window.StartDeckNative && window.StartDeckNative.setKeepScreenOn) {
      window.StartDeckNative.setKeepScreenOn(false);
    }
  } catch (e0) {}
  try {
    if (wakeLockObj && wakeLockObj.release) {
      wakeLockObj.release();
    }
  } catch (e) {}
  wakeLockObj = null;
}

function enterOffline() {
  isOffline = true;
  tabBeforeOffline = (currentTab && currentTab !== "__screensaver__") ? currentTab : "home";
  setTab("__screensaver__", true);
  releaseWakeLock();
  updateClockBars();
  document.getElementById("clk_temps").textContent = "PC Offline \u2022 Waiting to reconnect...";
  document.getElementById("clk_temps").style.display = "inline-block";
  document.getElementById("clk_weather").style.display = "none";
  document.getElementById("clk_song").textContent = "PC Offline";
  document.getElementById("clk_artist").textContent = "";
  lastPlaying = false;
  applyPlayIcons(false);
}

function updateStatus() {
  if (statusBusy) return;
  statusBusy = true;
  var x = new XMLHttpRequest();
  var reqGuard = setTimeout(function() {
    try { x.abort(); } catch (e) {}
  }, 2500);
  x.onreadystatechange = function() {
    if (x.readyState === 4) {
      clearTimeout(reqGuard);
      statusBusy = false;
      if (x.status !== 200) {
        failCount++;
        if (failCount >= 2 && !isOffline) {
          enterOffline();
        }
        scheduleStatus(isOffline ? 3000 : 500);
        return;
      }
      failCount = 0;
      try {
        var d = JSON.parse(x.responseText);
        if (!lastBoot) {
          lastBoot = d.boot;
        } else if (d.boot && d.boot !== lastBoot) {
          location.reload();
          return;
        }
        if (isOffline) {
          isOffline = false;
          setTab(tabBeforeOffline, true);
          requestWakeLock();
          updateClockBars();
        }
        latestData = d;
        if (d.config_rev && d.config_rev !== lastConfigRev) {
          lastConfigRev = d.config_rev;
          fetchLayout();
        }
        if (d.weather && d.weather.text) {
          document.getElementById("clk_weather").textContent = d.weather.text;
        }
        renderStats(d.stats);

        var m = d.media;
        document.getElementById("song").textContent = m.title;
        document.getElementById("artist").textContent = m.artist;
        document.getElementById("clk_song").textContent = m.title;
        document.getElementById("clk_artist").textContent = m.artist;

        var img = document.getElementById("thumb");
        if (m.has_thumb) {
          if (m.thumb_rev !== lastThumbRev) {
            lastThumbRev = m.thumb_rev;
            img.src = "/thumb?v=" + m.thumb_rev;
          }
          img.style.display = "block";
        } else {
          lastThumbRev = m.thumb_rev;
          img.style.display = "none";
        }

        var accent = m.accent || "#6366f1";
        lastAccent = accent;
        document.getElementById("nowplay_card").style.borderColor = accent;
        document.getElementById("pp_btn").style.backgroundColor = accent;
        document.getElementById("pp_btn").style.borderColor = accent;
        var pb = document.getElementById("prog_bar");
        pb.style.backgroundColor = accent;
        var pct = (m.dur > 0) ? Math.min(100, Math.max(0, (m.pos / m.dur) * 100)) : 0;
        pb.style.width = pct.toFixed(1) + "%";

        var nowMs = new Date().getTime();
        var srvPlaying = !!m.playing;
        if (optimisticTarget !== null) {
          if (srvPlaying === optimisticTarget || nowMs >= optimisticUntil) {
            optimisticTarget = null;
            optimisticUntil = 0;
            lastPlaying = srvPlaying;
            applyPlayIcons(lastPlaying);
          }
        } else {
          lastPlaying = srvPlaying;
          applyPlayIcons(lastPlaying);
        }
      } catch (e) {}
      scheduleStatus(600);
    }
  };
  x.open("GET", "/status?t=" + new Date().getTime(), true);
  x.send();
}

try {
  var saved = localStorage.getItem("deck_tab");
  if (saved) currentTab = saved;
} catch (e) {}

if (document.addEventListener) {
  document.addEventListener("visibilitychange", function() {
    if (!document.hidden && !isOffline) requestWakeLock();
  }, false);
}

var targetWave = [];
var curWave = [];
for (var wi = 0; wi < 32; wi++) { targetWave.push(0); curWave.push(0); }
var wavePhase = 0;
var isLegacyPlayBook = /PlayBook|RIM Tablet/i.test(navigator.userAgent || "");

function waveEnabled() {
  return (!layoutCfg || layoutCfg.wave_bg !== false);
}

function drawSineLayer(ctx, w, h, freq, phase, ampScale, bandOffset, bandSpan, strokeCol, lineW, alpha, fillAlpha) {
  var N = isLegacyPlayBook ? 32 : 64;
  var cy = h * 0.5;
  var pts = [];
  for (var i = 0; i <= N; i++) {
    var t = i / N;
    var bi = Math.min(31, bandOffset + Math.floor(t * bandSpan));
    var localAmp = curWave[bi] / 100;
    var env = Math.pow(Math.sin(t * Math.PI), 0.65);
    var amp = h * ampScale * env * (0.25 + localAmp * 1.15);
    var y = cy + Math.sin(t * Math.PI * 2 * freq + phase) * amp;
    pts.push({x: t * w, y: y});
  }
  if (fillAlpha > 0) {
    ctx.beginPath();
    ctx.moveTo(0, cy);
    for (var f = 0; f < pts.length; f++) ctx.lineTo(pts[f].x, pts[f].y);
    ctx.lineTo(w, cy);
    ctx.closePath();
    ctx.globalAlpha = fillAlpha;
    ctx.fillStyle = strokeCol;
    ctx.fill();
  }
  ctx.beginPath();
  ctx.moveTo(pts[0].x, pts[0].y);
  for (var p = 0; p < pts.length - 1; p++) {
    var mx = (pts[p].x + pts[p + 1].x) * 0.5;
    var my = (pts[p].y + pts[p + 1].y) * 0.5;
    ctx.quadraticCurveTo(pts[p].x, pts[p].y, mx, my);
  }
  ctx.lineTo(pts[N].x, pts[N].y);
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = strokeCol;
  ctx.lineWidth = lineW;
  ctx.stroke();
}

function drawWaveLoop() {
  var cv = document.getElementById("wave_cv");
  if (!waveEnabled()) {
    if (cv) {
      cv.style.display = "none";
      if (cv.width > 0 && cv.height > 0) {
        cv.getContext("2d").clearRect(0, 0, cv.width, cv.height);
      }
    }
    setTimeout(drawWaveLoop, 500);
    return;
  }
  if (cv && cv.style.display === "none") cv.style.display = "block";
  if (cv && !isOffline) {
    var cw = cv.clientWidth || 0;
    var ch = cv.clientHeight || 0;
    var w = isLegacyPlayBook ? Math.max(1, Math.floor(cw * 0.5)) : cw;
    var h = isLegacyPlayBook ? Math.max(1, Math.floor(ch * 0.5)) : ch;
    if (w > 0 && h > 0) {
      if (cv.width !== w || cv.height !== h) {
        cv.width = w;
        cv.height = h;
      }
      var ctx = cv.getContext("2d");
      ctx.clearRect(0, 0, w, h);
      var anyActive = false;
      for (var i = 0; i < 32; i++) {
        var tgt = lastPlaying ? targetWave[i] : 0;
        var k = (tgt > curWave[i]) ? 0.55 : 0.25;
        curWave[i] = curWave[i] + (tgt - curWave[i]) * k;
        if (curWave[i] > 0.5) anyActive = true;
      }
      if (anyActive || lastPlaying) {
        var bass = 0, mid = 0, treb = 0;
        for (var b = 0; b < 8; b++) bass += curWave[b];
        for (var m = 8; m < 20; m++) mid += curWave[m];
        for (var tr = 20; tr < 32; tr++) treb += curWave[tr];
        bass /= 8; mid /= 12; treb /= 12;
        wavePhase += 0.06 + (bass + mid) * 0.0012;

        drawSineLayer(ctx, w, h, 2.2, -wavePhase, 0.44 * (0.2 + bass / 100), 0, 12, lastAccent, 3.5, 0.75, 0.14);
        drawSineLayer(ctx, w, h, 3.8, wavePhase * 1.35, 0.34 * (0.2 + (mid * 0.8 + bass * 0.35) / 100), 8, 14, "#38bdf8", 2.4, 0.62, 0);
        drawSineLayer(ctx, w, h, 6.2, -wavePhase * 2.1, 0.25 * (0.15 + (treb * 0.9 + mid * 0.3) / 100), 18, 14, "#ffffff", 1.5, 0.50, 0);
        ctx.globalAlpha = 1.0;
      }
    }
  }
  if (!isLegacyPlayBook && window.requestAnimationFrame) {
    window.requestAnimationFrame(drawWaveLoop);
  } else {
    setTimeout(drawWaveLoop, isLegacyPlayBook ? 50 : 25);
  }
}

function pollAudio() {
  if (!waveEnabled()) {
    for (var z0 = 0; z0 < 32; z0++) targetWave[z0] = 0;
    setTimeout(pollAudio, 1000);
    return;
  }
  var pMs = isLegacyPlayBook ? 75 : 40;
  if (!lastPlaying || isOffline) {
    for (var z = 0; z < 32; z++) targetWave[z] = 0;
    setTimeout(pollAudio, 200);
    return;
  }
  if (audioBusy) {
    setTimeout(pollAudio, pMs);
    return;
  }
  audioBusy = true;
  var x = new XMLHttpRequest();
  x.onreadystatechange = function() {
    if (x.readyState === 4) {
      audioBusy = false;
      if (x.status === 200) {
        try {
          var d = JSON.parse(x.responseText);
          var arr = d && d.b;
          if (arr && arr.length === 32) {
            for (var i = 0; i < 32; i++) {
              targetWave[i] = Math.max(0, Math.min(100, arr[i] || 0));
            }
          }
        } catch (e) {}
      }
      setTimeout(pollAudio, pMs);
    }
  };
  x.open("GET", "/audio?t=" + new Date().getTime(), true);
  x.send();
}

tickClockAndPomo();
setInterval(tickClockAndPomo, 1000);
fetchLayout();
requestWakeLock();
updateStatus();
pollAudio();
drawWaveLoop();
</script>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        try:
            self.connection.settimeout(15)
        except Exception:
            pass

    def _is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _check_access(self):
        ip = self.client_address[0]
        with CONFIG_LOCK:
            allowed = set(CONFIG.get("allowed_ips", ["127.0.0.1"]))
            allow_lan = bool(CONFIG.get("allow_lan", True))
        ok = ip in allowed or ip in ("127.0.0.1", "::1")
        if not ok and allow_lan:
            try:
                addr = ipaddress.ip_address(ip)
                ok = addr.is_private or addr.is_loopback
            except Exception:
                ok = False
        if not ok:
            print("Blocked:", ip, self.path)
            msg = f"Access denied for {ip}. On your PC, open http://127.0.0.1:8080/editor -> Network to enable local Wi-Fi access or add this IP."
            self._send_bytes(403, "text/plain; charset=utf-8", msg.encode("utf-8"))
            return False
        return True

    def _send_bytes(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _read_json_body(self, limit=262144):
        try:
            clen = int(self.headers.get("Content-Length", "0"))
        except Exception:
            clen = 0
        if clen <= 0 or clen > limit:
            return None
        try:
            return json.loads(self.rfile.read(clen).decode("utf-8"))
        except Exception:
            return None

    def _public_layout_locked(self):
        return {
            "spacing": CONFIG.get("spacing", 8),
            "radius": CONFIG.get("radius", 16),
            "wave_bg": bool(CONFIG.get("wave_bg", True)),
            "screensaver": CONFIG.get("screensaver", default_config()["screensaver"]),
            "tabs": CONFIG.get("tabs", []),
            "pc_info": {
                "host": PC_HOST,
                "ip": _get_lan_ip(),
                "port": 8080,
                "mac": PC_MAC,
                "apk_available": bool(_apk_path()),
                "apk_version": VERSION,
                "apk_version_code": apk_version_code(),
            },
        }

    def do_GET(self):
        if not self._check_access():
            return
        if self.path.startswith("/cmd/") or self.path.startswith("/tile/"):
            self._send_bytes(405, "text/plain", b"Method Not Allowed")
        elif self.path.startswith("/editor"):
            if not self._is_local():
                self._send_bytes(403, "text/plain", b"Localhost only")
                return
            self._send_bytes(200, "text/html; charset=utf-8", EDITOR_HTML.encode("utf-8"))
        elif self.path.startswith("/api/config"):
            if not self._is_local():
                self._send_bytes(403, "text/plain", b"Localhost only")
                return
            with CONFIG_LOCK:
                payload = {
                    "config": CONFIG,
                    "config_rev": CONFIG_REV,
                    "lan_ip": _get_lan_ip(),
                    "port": 8080,
                    "version": VERSION,
                    "channel": CHANNEL,
                }
            self._send_bytes(200, "application/json", json.dumps(payload).encode("utf-8"))
        elif self.path.startswith("/api/update/check"):
            if not self._is_local():
                self._send_bytes(403, "application/json", b'{"ok":false,"error":"Localhost only"}')
                return
            res = updater.check_for_update()
            self._send_bytes(200, "application/json", json.dumps(res).encode("utf-8"))
        elif self.path.startswith("/layout"):
            with CONFIG_LOCK:
                layout = self._public_layout_locked()
            self._send_bytes(200, "application/json", json.dumps(layout).encode("utf-8"))
        elif self.path.startswith("/download/startdeck.apk"):
            apk = _apk_path()
            if not apk:
                self._send_bytes(404, "text/plain", b"APK not found")
                return
            with open(apk, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Disposition", 'attachment; filename="StartDeck.apk"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            self.wfile.write(data)
        elif self.path.startswith("/audio"):
            with STATE_LOCK:
                aud = list(STATE.get("audio") or [0] * 32)
            self._send_bytes(200, "application/json", json.dumps({"b": aud}).encode("utf-8"))
        elif self.path.startswith("/status"):
            with STATE_LOCK:
                media_copy = dict(STATE["media"])
                if media_copy.get("playing") and media_copy.get("dur", 0) > 0 and _media_pos_ts > 0:
                    elapsed = max(0.0, time.monotonic() - _media_pos_ts)
                    media_copy["pos"] = round(min(media_copy["dur"], media_copy["pos"] + elapsed), 1)
                payload = {
                    "boot": STATE["boot"],
                    "stats": STATE["stats"],
                    "media": media_copy,
                    "weather": STATE["weather"],
                }
            with CONFIG_LOCK:
                payload["config_rev"] = CONFIG_REV
            self._send_bytes(200, "application/json", json.dumps(payload).encode("utf-8"))
        elif self.path.startswith("/installed_apps"):
            if not self._is_local():
                self._send_bytes(403, "application/json", b'{"ok":false,"error":"Localhost only"}')
                return
            if "refresh=1" in self.path:
                _scan_installed_apps()
            else:
                with APPS_LOCK:
                    empty = not APP_CATALOG
                if empty:
                    _scan_installed_apps()
            with APPS_LOCK:
                raw_apps = list(APP_CATALOG.values())
            apps = _rank_installed_apps(raw_apps)
            self._send_bytes(200, "application/json", json.dumps({"apps": apps}).encode("utf-8"))
        elif self.path.startswith("/app_icon/"):
            icon_id = self.path.split("/app_icon/")[1].split("?")[0]
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", icon_id):
                self._send_bytes(400, "text/plain", b"Bad icon id")
                return
            png_path = os.path.join(ICON_DIR, f"{icon_id}.png")
            if os.path.exists(png_path):
                with open(png_path, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
            else:
                self._send_bytes(404, "text/plain", b"")
        elif self.path.startswith("/thumb"):
            with STATE_LOCK:
                tb = STATE["thumb_bytes"]
            if tb:
                self._send_bytes(200, "image/jpeg", tb)
            else:
                self._send_bytes(404, "text/plain", b"")
        else:
            self._send_bytes(200, "text/html; charset=utf-8", HTML.encode("utf-8"))

    def do_POST(self):
        if not self._check_access():
            return
        global CONFIG_REV, CONFIG
        if self.path.startswith("/api/config"):
            if not self._is_local():
                self._send_bytes(403, "application/json", b'{"ok":false,"error":"Localhost only"}')
                return
            raw = self._read_json_body()
            if raw is None:
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid JSON"}')
                return
            sanitized = _sanitize_config(raw)
            with CONFIG_LOCK:
                CONFIG = sanitized
                CONFIG_REV += 1
                _save_config_locked()
                resp = {"ok": True, "config": CONFIG, "config_rev": CONFIG_REV}
            self._send_bytes(200, "application/json", json.dumps(resp).encode("utf-8"))
        elif self.path.startswith("/api/reset_config"):
            if not self._is_local():
                self._send_bytes(403, "application/json", b'{"ok":false,"error":"Localhost only"}')
                return
            with CONFIG_LOCK:
                CONFIG = _sanitize_config(default_config())
                CONFIG_REV += 1
                _save_config_locked()
                resp = {"ok": True, "config": CONFIG, "config_rev": CONFIG_REV}
            self._send_bytes(200, "application/json", json.dumps(resp).encode("utf-8"))
        elif self.path.startswith("/api/browse_exe"):
            if not self._is_local():
                self._send_bytes(403, "application/json", b'{"ok":false,"error":"Localhost only"}')
                return
            res = _browse_exe_dialog()
            self._send_bytes(200, "application/json", json.dumps(res).encode("utf-8"))
        elif self.path.startswith("/api/update/apply"):
            if not self._is_local():
                self._send_bytes(403, "application/json", b'{"ok":false,"error":"Localhost only"}')
                return
            req = self._read_json_body(4096) or {}
            dl_url = req.get("download_url", "")
            if not dl_url:
                chk = updater.check_for_update()
                if chk.get("ok") and chk.get("has_update"):
                    dl_url = chk.get("download_url", "")
            if not dl_url:
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"No update package available"}')
                return
            updater.spawn_apply_update(dl_url)
            self._send_bytes(200, "application/json", b'{"ok":true}')
        elif self.path.startswith("/tile/"):
            tile_id = self.path.split("/tile/")[1].split("?")[0]
            ok, err = run_tile(tile_id)
            if ok is None:
                body = json.dumps({"ok": False, "error": err}).encode("utf-8")
                self._send_bytes(404, "application/json", body)
            elif ok:
                self._send_bytes(200, "application/json", b'{"ok":true}')
            else:
                body = json.dumps({"ok": False, "error": err}).encode("utf-8")
                self._send_bytes(200, "application/json", body)
        elif self.path.startswith("/cmd/"):
            cmd = self.path.split("/cmd/")[1].split("?")[0]
            ok, err = run_command(cmd)
            if ok is None:
                body = json.dumps({"ok": False, "error": err}).encode("utf-8")
                self._send_bytes(404, "application/json", body)
            elif ok:
                self._send_bytes(200, "application/json", b'{"ok":true}')
            else:
                body = json.dumps({"ok": False, "error": err}).encode("utf-8")
                self._send_bytes(200, "application/json", body)
        else:
            self._send_bytes(404, "text/plain", b"Not Found")

    def log_message(self, fmt, *args):
        pass


class DeckServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def run_server():
    _load_usage()
    _load_slots()
    load_config()
    threading.Thread(target=_scan_installed_apps, daemon=True).start()
    threading.Thread(target=_sensor_helper_loop, daemon=True).start()
    threading.Thread(target=_audio_helper_loop, daemon=True).start()
    threading.Thread(target=_weather_loop, daemon=True).start()
    threading.Thread(target=_poller_loop, daemon=True).start()
    threading.Thread(target=_udp_beacon_loop, daemon=True).start()
    print(f"PlayBook Stream Deck running at http://{_get_lan_ip()}:8080 (Editor: http://127.0.0.1:8080/editor)")
    DeckServer(("0.0.0.0", 8080), Handler).serve_forever()


if __name__ == "__main__":
    run_server()
