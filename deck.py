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
import urllib.parse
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
DEVICES_LOCK = threading.Lock()
CONNECTED_DEVICES = {}


def _classify_device(ua, is_app=False):
    u = (ua or "").lower()
    if is_app:
        return "Android App"
    if "playbook" in u or "rim tablet" in u:
        return "BlackBerry PlayBook"
    if "ipad" in u:
        return "iPad"
    if "iphone" in u:
        return "iPhone"
    if "android" in u:
        return "Android Browser"
    if "windows" in u or "macintosh" in u or "x11" in u:
        return "PC Browser"
    return "Browser"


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
        "devices": {},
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
            "idle_timeout": 5,
            "idle_dim": True,
            "offline_sleep_min": 10,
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
                "show_volume": True,
                "stats_flex": 1,
                "nowplay_flex": 1,
                "volume_flex": 1,
                "row_flex": [],
                "tiles": [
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
                "show_volume": False,
                "stats_flex": 1,
                "nowplay_flex": 1,
                "volume_flex": 1,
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
                "show_volume": False,
                "stats_flex": 1,
                "nowplay_flex": 1,
                "volume_flex": 1,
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
                "show_volume": False,
                "stats_flex": 1,
                "nowplay_flex": 1,
                "volume_flex": 1,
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


def _sanitize_layout_fields(raw, fallback):
    out = {
        "spacing": fallback.get("spacing", 8),
        "radius": fallback.get("radius", 16),
        "wave_bg": bool(fallback.get("wave_bg", True)),
        "screensaver": dict(fallback.get("screensaver") or default_config()["screensaver"]),
        "tabs": [dict(x) for x in (fallback.get("tabs") or [])],
    }
    if not isinstance(raw, dict):
        return out
    try:
        out["spacing"] = max(2, min(24, int(raw.get("spacing", out["spacing"]))))
    except Exception:
        pass
    try:
        out["radius"] = max(4, min(28, int(raw.get("radius", out["radius"]))))
    except Exception:
        pass
    out["wave_bg"] = bool(raw.get("wave_bg", out["wave_bg"]))

    raw_sv = raw.get("screensaver")
    if isinstance(raw_sv, dict):
        try:
            idle_t = max(0, min(60, int(raw_sv.get("idle_timeout", 5))))
        except Exception:
            idle_t = 5
        try:
            off_s = max(0, min(60, int(raw_sv.get("offline_sleep_min", 10))))
        except Exception:
            off_s = 10
        out["screensaver"] = {
            "style": "analog" if raw_sv.get("style") == "analog" else "digital",
            "hour24": bool(raw_sv.get("hour24", True)),
            "show_seconds": bool(raw_sv.get("show_seconds", False)),
            "show_widgets": bool(raw_sv.get("show_widgets", True)),
            "show_player": bool(raw_sv.get("show_player", True)),
            "show_clock_tab": bool(raw_sv.get("show_clock_tab", True)),
            "idle_timeout": idle_t,
            "idle_dim": bool(raw_sv.get("idle_dim", True)),
            "offline_sleep_min": off_s,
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
        volume_flex = _clamp_flex(t.get("volume_flex", 1))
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
            "show_volume": bool(t.get("show_volume", False)),
            "stats_flex": stats_flex,
            "nowplay_flex": nowplay_flex,
            "volume_flex": volume_flex,
            "row_flex": row_flex,
            "tiles": clean_tiles,
        })
    if tabs:
        home_idx = next((idx for idx, tb in enumerate(tabs) if tb.get("id") == "home"), -1)
        if home_idx > 0:
            tabs.insert(0, tabs.pop(home_idx))
        elif home_idx == -1:
            tabs.insert(0, out["tabs"][0])
        out["tabs"] = tabs
    return out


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

    lay = _sanitize_layout_fields(raw, d)
    for k in ("spacing", "radius", "wave_bg", "screensaver", "tabs"):
        d[k] = lay[k]

    devs = {}
    raw_devs = raw.get("devices")
    if isinstance(raw_devs, dict):
        for cid, dv in raw_devs.items():
            if not isinstance(dv, dict):
                continue
            k_id = str(cid or dv.get("id") or "").strip()[:64]
            if not k_id:
                continue
            try:
                dw = max(240, min(3840, int(dv.get("w", 1024))))
            except Exception:
                dw = 1024
            try:
                dh = max(240, min(3840, int(dv.get("h", 600))))
            except Exception:
                dh = 600
            is_cust = bool(dv.get("custom", False)) and isinstance(dv.get("layout"), dict)
            devs[k_id] = {
                "id": k_id,
                "name": str(dv.get("name") or "Device").strip()[:40] or "Device",
                "w": dw,
                "h": dh,
                "ip": str(dv.get("ip") or "")[:48],
                "app": bool(dv.get("app", False)),
                "custom": is_cust,
                "layout": _sanitize_layout_fields(dv.get("layout"), d) if is_cust else None,
            }
    d["devices"] = devs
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
    for dev in (CONFIG.get("devices") or {}).values():
        if isinstance(dev, dict) and dev.get("custom") and isinstance(dev.get("layout"), dict):
            for tab in dev["layout"].get("tabs", []):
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
            if not apps:
                for dev in (CONFIG.get("devices") or {}).values():
                    if isinstance(dev, dict) and dev.get("custom") and isinstance(dev.get("layout"), dict):
                        for tab in dev["layout"].get("tabs", []):
                            if tab.get("id") == target_tab_id:
                                apps = [dict(x) for x in tab.get("tiles", []) if x.get("type") == "app"]
                                break
                        if apps:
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
    global _pending_seek
    if cmd in ("seek_back", "seek_fwd"):
        if not MEDIA_OK:
            return False, "Media control not available"
        delta = -5.0 if cmd == "seek_back" else 5.0
        with _seek_lock:
            _pending_seek += delta
        _wake_event.set()
        print("Seek:", cmd)
        return True, ""
    if cmd in KEYS:
        if cmd in ("prev", "play_pause", "next") and MEDIA_OK:
            with _media_ctrl_lock:
                _pending_media_cmds.append((cmd, ""))
            _wake_event.set()
            def _delayed_wake():
                _media_dirty.set()
                _wake_event.set()
            threading.Timer(0.2, _delayed_wake).start()
            print("MediaCmd:", cmd)
            return True, ""
        press_key(KEYS[cmd])
        print("Key:", cmd)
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
_session_thumbs = {}
_session_thumb_rev = 0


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


def _friendly_app_name(aumid):
    raw = str(aumid or "").strip()
    if not raw:
        return "Media"
    low = raw.lower()
    known = (
        ("chrome", "Chrome"),
        ("msedge", "Edge"),
        ("edge", "Edge"),
        ("firefox", "Firefox"),
        ("brave", "Brave"),
        ("opera", "Opera"),
        ("spotify", "Spotify"),
        ("vlc", "VLC"),
        ("zunevideo", "Media Player"),
        ("zunemusic", "Media Player"),
        ("mediaplayer", "Media Player"),
        ("discord", "Discord"),
        ("telegram", "Telegram"),
        ("whatsapp", "WhatsApp"),
        ("youtube", "YouTube"),
        ("tidal", "Tidal"),
        ("applemusic", "Apple Music"),
        ("foobar", "foobar2000"),
        ("aimp", "AIMP"),
        ("potplayer", "PotPlayer"),
        ("mpc-hc", "MPC-HC"),
        ("mpv", "mpv"),
    )
    for k, label in known:
        if k in low:
            return label
    base = raw.split("!")[0].split("\\")[-1].split("/")[-1]
    if base.lower().endswith(".exe"):
        base = base[:-4]
    if "." in base:
        parts = [p for p in base.split(".") if p and p.lower() not in ("com", "org", "net", "app", "desktop", "exe")]
        if parts:
            base = parts[-1]
    base = base.strip(" _-")
    if not base:
        return "Media"
    if len(base) > 14:
        base = base[:14]
    return base[0].upper() + base[1:]


def _enumerate_sessions(mgr):
    out = []
    if mgr is None:
        return out
    try:
        all_s = mgr.get_sessions()
        n = all_s.size if all_s else 0
    except Exception:
        return out
    seen = {}
    for i in range(n):
        try:
            s = all_s.get_at(i)
            if s is None:
                continue
            aumid = str(getattr(s, "source_app_user_model_id", "") or f"app_{i}")
            cnt = seen.get(aumid, 0) + 1
            seen[aumid] = cnt
            sid = aumid if cnt == 1 else f"{aumid}#{cnt}"
            lbl = _friendly_app_name(aumid)
            if cnt > 1:
                lbl = f"{lbl} {cnt}"
            out.append((sid, lbl, s))
        except Exception:
            continue
    return out


def _match_app_volume(aumid, friendly_name):
    with STATE_LOCK:
        av_map = dict(STATE.get("app_volumes") or {})
    if not av_map:
        return None
    a_low = str(aumid or "").lower()
    f_low = str(friendly_name or "").lower()
    base = a_low.split("!")[0].split("\\")[-1].split("/")[-1]
    if base.endswith(".exe"):
        base = base[:-4]
    candidates = []
    for p, info in av_map.items():
        p_low = p.lower()
        score = 0
        if p_low == base or p_low == f_low or p_low == a_low:
            score = 3
        elif base and (p_low in base or base in p_low):
            score = 2
        elif (f_low and (p_low in f_low or f_low in p_low)) or (a_low and p_low in a_low):
            score = 1
        if score > 0:
            candidates.append((score, 1 if info.get("active") else 0, p, info))
    if not candidates:
        return None
    candidates.sort(key=lambda x: (-x[0], -x[1]))
    _sc, _act, proc, info = candidates[0]
    return {
        "proc": proc,
        "level": int(info.get("level", 100)),
        "muted": bool(info.get("muted", False)),
        "active": bool(info.get("active", False)),
    }


def _get_sorted_sessions(mgr):
    items = _enumerate_sessions(mgr)
    rows = []
    for orig_idx, (sid, lbl, s) in enumerate(items):
        is_pl = False
        try:
            pb = s.get_playback_info()
            is_pl = bool(pb and pb.playback_status == PlaybackStatus.PLAYING)
        except Exception:
            pass
        aumid = str(getattr(s, "source_app_user_model_id", "") or "")
        av = _match_app_volume(aumid, lbl)
        is_aud_active = bool(av and av.get("active"))
        has_aud = bool(av)
        prio = 0 if (is_pl or is_aud_active) else (1 if has_aud else 2)
        rows.append((prio, orig_idx, sid, lbl, s, {"id": sid, "name": lbl, "playing": is_pl or is_aud_active}))

    rows.sort(key=lambda r: (r[0], r[1]))
    sorted_items = [(r[2], r[3], r[4]) for r in rows]
    meta = [r[5] for r in rows]
    return sorted_items, meta


def _resolve_target_session(mgr):
    global _selected_session_id
    items, meta = _get_sorted_sessions(mgr)

    if not items:
        with _media_ctrl_lock:
            _selected_session_id = ""
        return "", None, meta

    with _media_ctrl_lock:
        want = _selected_session_id

    if want:
        for sid, _lbl, s in items:
            if sid == want:
                return sid, s, meta
        with _media_ctrl_lock:
            _selected_session_id = ""

    try:
        cur = mgr.get_current_session()
    except Exception:
        cur = None
    if cur is not None:
        cur_aumid = str(getattr(cur, "source_app_user_model_id", "") or "")
        for idx, (sid, _lbl, s) in enumerate(items):
            if s is cur or (cur_aumid and str(getattr(s, "source_app_user_model_id", "") or "") == cur_aumid and meta[idx]["playing"]):
                return sid, s, meta
        for sid, _lbl, s in items:
            if cur_aumid and str(getattr(s, "source_app_user_model_id", "") or "") == cur_aumid:
                return sid, s, meta

    for idx, (sid, _lbl, s) in enumerate(items):
        if meta[idx]["playing"]:
            return sid, s, meta

    return items[0][0], items[0][2], meta


async def _read_session_snapshot(sid, lbl, session):
    global _session_thumb_rev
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

    track_key = (title, artist)
    prev = _session_thumbs.get(sid)
    need_thumb = (prev is None) or (prev.get("key") != track_key) or (bool(info.thumbnail) and not prev.get("bytes"))
    if need_thumb:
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
        _session_thumb_rev += 1
        prev = {
            "key": track_key,
            "bytes": new_bytes,
            "accent": new_accent,
            "rev": _session_thumb_rev,
        }
        _session_thumbs[sid] = prev

    aumid = str(getattr(session, "source_app_user_model_id", "") or "")
    app_vol = _match_app_volume(aumid, lbl)
    return {
        "id": sid,
        "name": lbl,
        "title": title,
        "artist": artist,
        "playing": playing,
        "has_thumb": bool(prev.get("bytes")),
        "thumb_rev": prev.get("rev", 0),
        "accent": prev.get("accent", "#6366f1"),
        "pos": round(pos_s, 1),
        "dur": round(dur_s, 1),
        "app_vol": app_vol,
    }, prev.get("bytes", b"")


async def _read_media_async():
    global _media_mgr, _mgr_token, _media_pos_ts
    global _cached_track_key, _cached_thumb_bytes, _cached_accent, _thumb_rev
    if _media_mgr is None:
        _media_mgr = await MediaManager.request_async()
        try:
            _mgr_token = _media_mgr.add_current_session_changed(_on_session_changed)
        except Exception:
            pass

    _session_changed.clear()
    try:
        chosen_id, session, sessions_meta = _resolve_target_session(_media_mgr)
        sorted_items, _ = _get_sorted_sessions(_media_mgr)
    except Exception:
        _detach_session()
        _media_mgr = await MediaManager.request_async()
        try:
            _mgr_token = _media_mgr.add_current_session_changed(_on_session_changed)
        except Exception:
            pass
        chosen_id, session, sessions_meta = _resolve_target_session(_media_mgr)
        sorted_items, _ = _get_sorted_sessions(_media_mgr)
    if session is not _attached_session:
        _attach_session(session)

    if not session:
        _media_pos_ts = 0.0
        _session_thumbs.clear()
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
            "sessions": sessions_meta,
            "session_id": "",
            "app_vol": None,
            "all_sessions": [],
        }

    all_sessions = []
    chosen_snap = None
    chosen_bytes = b""
    live_sids = set()
    for sid, lbl, s_obj in sorted_items:
        live_sids.add(sid)
        try:
            snap, tbytes = await _read_session_snapshot(sid, lbl, s_obj)
            all_sessions.append(snap)
            if sid == chosen_id or (chosen_snap is None and s_obj is session):
                chosen_snap = snap
                chosen_bytes = tbytes
        except Exception:
            continue

    for stale in [k for k in list(_session_thumbs.keys()) if k not in live_sids]:
        _session_thumbs.pop(stale, None)

    _media_pos_ts = time.monotonic()
    if chosen_snap is None:
        return {
            "title": "Nothing Playing",
            "artist": "",
            "playing": False,
            "has_thumb": False,
            "thumb_rev": _thumb_rev,
            "accent": "#6366f1",
            "pos": 0,
            "dur": 0,
            "sessions": sessions_meta,
            "session_id": "",
            "app_vol": None,
            "all_sessions": all_sessions,
        }

    _cached_track_key = (chosen_snap["title"], chosen_snap["artist"])
    _cached_thumb_bytes = chosen_bytes
    _cached_accent = chosen_snap["accent"]
    _thumb_rev = chosen_snap["thumb_rev"]

    return {
        "title": chosen_snap["title"],
        "artist": chosen_snap["artist"],
        "playing": chosen_snap["playing"],
        "has_thumb": chosen_snap["has_thumb"],
        "thumb_rev": chosen_snap["thumb_rev"],
        "accent": chosen_snap["accent"],
        "pos": chosen_snap["pos"],
        "dur": chosen_snap["dur"],
        "sessions": sessions_meta,
        "session_id": chosen_id,
        "app_vol": chosen_snap["app_vol"],
        "all_sessions": all_sessions,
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
        "sessions": [],
        "session_id": "",
        "app_vol": None,
        "all_sessions": [],
    },
    "thumb_bytes": b"",
    "weather": {"text": ""},
    "audio": [0] * 32,
    "volume": {"level": 50, "muted": False},
    "app_volumes": {},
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
_audio_stdin_lock = threading.Lock()
_seek_lock = threading.Lock()
_pending_seek = 0.0
_pending_seek_abs = None
_pending_seek_sid = ""
_media_ctrl_lock = threading.Lock()
_selected_session_id = ""
_pending_media_cmds = []


def _send_audio_cmd(line):
    with _audio_stdin_lock:
        p = _audio_proc
        if p is not None and p.poll() is None and p.stdin:
            try:
                p.stdin.write(line + "\n")
                p.stdin.flush()
                return True
            except Exception:
                pass
    return False


def _find_session_by_id(mgr, target_sid):
    if target_sid:
        for sid, _lbl, s in _enumerate_sessions(mgr):
            if sid == target_sid:
                return s
    _cid, s, _meta = _resolve_target_session(mgr)
    return s


async def _seek_media_async(delta_sec=0.0, abs_sec=None, target_sid=""):
    global _media_mgr, _mgr_token
    if _media_mgr is None:
        _media_mgr = await MediaManager.request_async()
        try:
            _mgr_token = _media_mgr.add_current_session_changed(_on_session_changed)
        except Exception:
            pass
    session = _find_session_by_id(_media_mgr, target_sid)
    if session is None:
        return
    if not target_sid and session is not _attached_session:
        _attach_session(session)
    tl = session.get_timeline_properties()
    if not tl:
        return
    start_s = tl.start_time.total_seconds() if getattr(tl, "start_time", None) else 0.0
    end_s = tl.end_time.total_seconds() if getattr(tl, "end_time", None) else 0.0
    raw_pos = tl.position.total_seconds() if getattr(tl, "position", None) else 0.0
    try:
        pb = session.get_playback_info()
        if pb and pb.playback_status == PlaybackStatus.PLAYING:
            lut = getattr(tl, "last_updated_time", None)
            if lut is not None:
                now_dt = datetime.now(lut.tzinfo or timezone.utc)
                d = (now_dt - lut).total_seconds()
                if 0.0 < d < 7200.0:
                    raw_pos += d
    except Exception:
        pass
    if abs_sec is not None:
        target_s = start_s + float(abs_sec)
    else:
        target_s = raw_pos + float(delta_sec)
    if end_s > start_s:
        target_s = max(start_s, min(end_s, target_s))
    else:
        target_s = max(start_s, target_s)
    ticks = int(round(target_s * 10_000_000))
    await session.try_change_playback_position_async(ticks)
    _media_dirty.set()


async def _media_cmd_async(cmd, target_sid=""):
    global _media_mgr, _mgr_token
    if _media_mgr is None:
        _media_mgr = await MediaManager.request_async()
        try:
            _mgr_token = _media_mgr.add_current_session_changed(_on_session_changed)
        except Exception:
            pass
    session = _find_session_by_id(_media_mgr, target_sid)
    ok = False
    if session is not None:
        try:
            if cmd == "play_pause":
                ok = bool(await session.try_toggle_play_pause_async())
            elif cmd == "prev":
                ok = bool(await session.try_skip_previous_async())
            elif cmd == "next":
                ok = bool(await session.try_skip_next_async())
        except Exception:
            ok = False
    if not ok and not target_sid and cmd in KEYS:
        press_key(KEYS[cmd])
    _media_dirty.set()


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
                if line.startswith("A "):
                    try:
                        items = json.loads(line[2:])
                        if isinstance(items, list):
                            new_map = {}
                            for it in items:
                                if isinstance(it, dict) and it.get("p"):
                                    p = str(it["p"]).lower()
                                    new_map[p] = {
                                        "level": max(0, min(100, int(it.get("v", 100)))),
                                        "muted": bool(it.get("m", 0)),
                                        "active": bool(it.get("a", 0)),
                                    }
                            with STATE_LOCK:
                                STATE["app_volumes"] = new_map
                    except Exception:
                        pass
                    continue
                if line.startswith("V "):
                    parts = line.split()
                    if len(parts) >= 3:
                        try:
                            lvl = max(0, min(100, int(parts[1])))
                            muted = (parts[2] == "1")
                            with STATE_LOCK:
                                STATE["volume"] = {"level": lvl, "muted": muted}
                        except Exception:
                            pass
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
    global _media_mgr, _pending_seek, _pending_seek_abs, _pending_seek_sid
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
            cmds_to_run = []
            with _media_ctrl_lock:
                if _pending_media_cmds:
                    cmds_to_run = list(_pending_media_cmds)
                    _pending_media_cmds.clear()
            for mc in cmds_to_run:
                try:
                    c_name, c_sid = mc if isinstance(mc, tuple) else (mc, "")
                    loop.run_until_complete(_media_cmd_async(c_name, c_sid))
                except Exception:
                    pass
            seek_delta = 0.0
            seek_abs = None
            seek_sid = ""
            with _seek_lock:
                if _pending_seek_abs is not None:
                    seek_abs = _pending_seek_abs
                    seek_sid = _pending_seek_sid
                    _pending_seek_abs = None
                    _pending_seek = 0.0
                    _pending_seek_sid = ""
                elif _pending_seek != 0.0:
                    seek_delta = _pending_seek
                    seek_sid = _pending_seek_sid
                    _pending_seek = 0.0
                    _pending_seek_sid = ""
            if seek_abs is not None:
                try:
                    loop.run_until_complete(_seek_media_async(abs_sec=seek_abs, target_sid=seek_sid))
                except Exception:
                    pass
            elif seek_delta != 0.0:
                try:
                    loop.run_until_complete(_seek_media_async(delta_sec=seek_delta, target_sid=seek_sid))
                except Exception:
                    pass
            # Cheap local check so new sessions or playback changes are never missed
            if _media_mgr is not None and not _media_dirty.is_set():
                try:
                    chosen_id, cur, meta = _resolve_target_session(_media_mgr)
                    sig = (chosen_id, tuple((m["id"], m["playing"]) for m in meta))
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
                    last_sig = (
                        media.get("session_id", ""),
                        tuple((m["id"], m["playing"]) for m in media.get("sessions") or ()),
                    )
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
                        "sessions": [],
                        "session_id": "",
                        "app_vol": None,
                        "all_sessions": [],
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
    background: #000000;
    color: #e2e8f0;
    font-family: Roboto, Arial, sans-serif;
    margin: 0;
    padding: 8px;
    height: 100%;
    box-sizing: border-box;
    overflow: hidden;
  }
  table.shell {
    position: relative;
    top: 0;
    left: 0;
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
    background: #050508;
    border: 1px solid #181a24;
    font-size: 14px;
    font-weight: bold;
    padding: 4px;
  }
  td.stat {
    background: rgba(5, 7, 11, 0.90);
    border-color: #182030;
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
    background: rgba(7, 6, 12, 0.90);
    border: 1px solid #201c34;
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
    padding: 6px 4px 2px 4px;
    box-sizing: border-box;
  }
  table.np_float_tbl {
    position: relative;
    z-index: 1;
    width: 100%;
    height: 100%;
    border-collapse: separate;
    border-spacing: 0;
    table-layout: fixed;
  }
  table.np_float_tbl td {
    height: 100%;
    padding: 4px 5px;
    vertical-align: middle;
  }
  table.np_float_tbl td.np_first { padding-left: 0; }
  table.np_float_tbl td.np_last { padding-right: 0; }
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
  #thumb_box {
    width: 44px;
    height: 44px;
    border-radius: 10px;
    background: #2b2540;
    overflow: hidden;
  }
  #thumb {
    width: 100%;
    height: 100%;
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
    width: 50px;
    height: 46px;
    border-radius: 14px;
    background: rgba(28, 25, 48, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.25);
    box-shadow: 0 10px 24px rgba(0, 0, 0, 0.55);
    text-align: center;
    display: inline-block;
    vertical-align: middle;
    margin: 0 4px;
    cursor: pointer;
    padding-top: 11px;
    box-sizing: border-box;
  }
  .ctrl.primary {
    width: 92px;
    height: 52px;
    border-radius: 16px;
    background: #6366f1;
    border-color: #818cf8;
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.6), 0 0 20px rgba(99, 102, 241, 0.35);
    padding-top: 11px;
  }
  #row_nowplay .ctrl {
    width: 100%;
    height: 100%;
    display: table;
    border-collapse: separate;
    overflow: hidden;
    margin: 0;
    padding: 0;
    -webkit-border-radius: 16px;
    border-radius: 16px;
  }
  #row_nowplay .ctrl.primary {
    border-radius: 16px;
  }
  .ctrl_in {
    display: table-cell;
    vertical-align: middle;
    text-align: center;
    font-size: 15px;
    font-weight: bold;
    color: #e2e8f0;
  }
  .card.volcard {
    width: 100%;
    height: 100%;
    background: rgba(5, 8, 12, 0.90);
    border: 1px solid #1a2230;
    padding: 10px 12px;
  }
  table.vol_tbl {
    width: 100%;
    height: 100%;
    border-collapse: separate;
    border-spacing: 0;
    table-layout: fixed;
  }
  table.vol_tbl td {
    height: 100%;
    vertical-align: middle;
    padding: 0;
  }
  .vol_mute_btn {
    width: 58px;
    height: 100%;
    -webkit-border-radius: 12px;
    border-radius: 12px;
    background: rgba(35, 42, 60, 0.85);
    border: 1px solid #3b465e;
    display: table;
    border-collapse: separate;
    overflow: hidden;
    cursor: pointer;
    box-sizing: border-box;
  }
  .vol_mute_in {
    display: table-cell;
    vertical-align: middle;
    text-align: center;
  }
  .vol_mute_btn.muted {
    background: rgba(239, 68, 68, 0.25);
    border-color: #ef4444;
  }
  .vol_mute_btn svg {
    width: 24px;
    height: 24px;
    display: block;
    margin: 0 auto;
  }
  .vol_track {
    position: relative;
    width: 100%;
    height: 100%;
    cursor: pointer;
    -webkit-user-select: none;
    user-select: none;
  }
  .vol_bars {
    position: absolute;
    left: 0;
    right: 0;
    top: 0;
    bottom: 0;
    pointer-events: none;
  }
  .vol_bar {
    position: absolute;
    bottom: 0;
    border-radius: 4px 4px 2px 2px;
    background: rgba(148, 163, 184, 0.22);
  }
  .vol_bar.on {
    background: #4ade80;
  }
  .vol_bar.on.muted {
    background: #64748b;
  }
  .vol_pct {
    position: absolute;
    top: 0;
    left: 2px;
    z-index: 2;
    font-size: 13px;
    font-weight: bold;
    color: #f8fafc;
    text-shadow: 0 1px 3px rgba(0,0,0,0.8);
    pointer-events: none;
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
  .np_src_bar {
    position: relative;
    margin-bottom: 8px;
    width: 100%;
  }
  .np_src_seg {
    position: relative;
    width: 100%;
    height: 46px;
    background: rgba(3, 4, 8, 0.92);
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 14px;
    padding: 4px;
    box-sizing: border-box;
  }
  .np_src_inner {
    position: relative;
    width: 100%;
    height: 100%;
  }
  .np_src_thumb {
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    width: 0;
    border-radius: 10px;
    background: rgba(99, 102, 241, 0.44);
    border: 1px solid #818cf8;
    box-shadow: 0 4px 14px rgba(99, 102, 241, 0.35);
    pointer-events: none;
    z-index: 0;
    -webkit-transition: left 0.22s ease, width 0.22s ease;
    transition: left 0.22s ease, width 0.22s ease;
  }
  table.np_src_tbl {
    position: relative;
    z-index: 1;
    width: 100%;
    height: 100%;
    border-collapse: collapse;
    table-layout: fixed;
  }
  td.np_src_opt {
    text-align: center;
    vertical-align: middle;
    font-size: 15px;
    font-weight: bold;
    color: #94a3b8;
    cursor: pointer;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    padding: 0 8px;
    -webkit-user-select: none;
    user-select: none;
  }
  td.np_src_opt.active { color: #ffffff; }
  td.np_src_more {
    width: 64px;
    text-align: center;
    vertical-align: middle;
    font-size: 14px;
    font-weight: bold;
    color: #cbd5e1;
    cursor: pointer;
    border-left: 1px solid rgba(148, 163, 184, 0.22);
    -webkit-user-select: none;
    user-select: none;
  }
  .np_src_dot {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 4px;
    background: #64748b;
    margin-right: 7px;
    vertical-align: middle;
  }
  .np_src_dot.play { background: #4ade80; }
  .np_src_menu {
    position: absolute;
    top: 50px;
    right: 0;
    z-index: 25;
    min-width: 180px;
    max-width: 260px;
    background: #161824;
    border: 1px solid #3b4260;
    border-radius: 12px;
    box-shadow: 0 12px 28px rgba(0, 0, 0, 0.72);
    padding: 6px;
    display: none;
  }
  .np_src_item {
    padding: 11px 14px;
    border-radius: 9px;
    font-size: 15px;
    font-weight: bold;
    color: #cbd5e1;
    cursor: pointer;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .np_src_item.active {
    background: rgba(99, 102, 241, 0.35);
    color: #ffffff;
  }
  #media_hub {
    width: 100%;
    height: 100%;
    overflow: hidden;
    box-sizing: border-box;
  }
  .mh_card {
    background: rgba(7, 6, 12, 0.90);
    border: 1px solid #201c34;
    border-radius: 16px;
    padding: 10px 14px;
    margin-bottom: 8px;
    text-align: left;
    overflow: hidden;
    box-sizing: border-box;
  }
  .mh_card.mh_compact { padding: 6px 10px; }
  .mh_card.mh_compact .mh_hdr { margin-bottom: 3px; font-size: 11px; }
  .mh_card.mh_compact .mh_badge { padding: 2px 8px; font-size: 11px; }
  .mh_card.mh_compact .prog_touch { padding: 3px 0; }
  .mh_card.mh_compact .mh_ctrls { margin: 3px 0; }
  .mh_card.mh_compact .np_appvol_card { height: 28px; padding: 2px 6px; }
  .mh_card.mh_compact .np_vol_mute { width: 34px; height: 22px; }
  .mh_card.mh_compact .np_vol_track { height: 22px; }
  .mh_hdr {
    margin-bottom: 6px;
    font-size: 13px;
    font-weight: bold;
    color: #e2e8f0;
  }
  .mh_badge {
    display: inline-block;
    padding: 4px 12px;
    border-radius: 999px;
    background: rgba(99, 102, 241, 0.25);
    border: 1px solid rgba(129, 140, 248, 0.50);
    color: #ffffff;
    font-size: 13px;
  }
  .mh_ctrls {
    height: 52px;
    margin: 6px 0;
  }
  .mh_ctrls .ctrl {
    width: 100%;
    height: 100%;
    display: table;
    border-collapse: separate;
    overflow: hidden;
    margin: 0;
    padding: 0;
    -webkit-border-radius: 16px;
    border-radius: 16px;
  }
  .mh_ctrls .ctrl.primary {
    border-radius: 16px;
  }
  .mh_empty {
    background: rgba(7, 6, 12, 0.90);
    border: 1px solid #201c34;
    border-radius: 16px;
    padding: 36px 18px;
    text-align: center;
    color: #94a3b8;
    font-size: 16px;
    font-weight: bold;
  }
  .np_appvol_card {
    width: 100%;
    height: 36px;
    background: rgba(4, 6, 10, 0.88);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 12px;
    padding: 4px 8px;
    box-sizing: border-box;
  }
  table.np_av_tbl {
    width: 100%;
    height: 100%;
    border-collapse: separate;
    border-spacing: 0;
    table-layout: fixed;
  }
  table.np_av_tbl td {
    height: 100%;
    vertical-align: middle;
    padding: 0;
  }
  .np_vol_mute {
    width: 42px;
    height: 28px;
    -webkit-border-radius: 8px;
    border-radius: 8px;
    background: rgba(35, 42, 60, 0.85);
    border: 1px solid #3b465e;
    display: table;
    border-collapse: separate;
    overflow: hidden;
    cursor: pointer;
    box-sizing: border-box;
  }
  .np_vol_mute.muted {
    background: rgba(239, 68, 68, 0.25);
    border-color: #ef4444;
  }
  .np_vol_mute svg {
    width: 17px;
    height: 17px;
    display: block;
    margin: 0 auto;
  }
  .np_vol_track {
    position: relative;
    width: 100%;
    height: 28px;
    cursor: pointer;
    -webkit-user-select: none;
    user-select: none;
  }
  .np_vol_bars {
    position: absolute;
    left: 0;
    right: 0;
    top: 0;
    bottom: 0;
    pointer-events: none;
  }
  .np_vol_bar {
    position: absolute;
    bottom: 0;
    border-radius: 3px 3px 1px 1px;
    background: rgba(148, 163, 184, 0.22);
  }
  .np_vol_bar.on { background: #38bdf8; }
  .np_vol_bar.on.muted { background: #64748b; }
  .np_vol_pct {
    position: absolute;
    top: 0;
    left: 2px;
    z-index: 2;
    font-size: 11px;
    font-weight: bold;
    color: #f8fafc;
    text-shadow: 0 1px 3px rgba(0,0,0,0.85);
    pointer-events: none;
  }
  table.prog_tbl {
    width: 100%;
    border-collapse: collapse;
    table-layout: fixed;
  }
  .prog_time {
    width: 42px;
    font-size: 11px;
    color: #94a3b8;
    font-weight: bold;
    white-space: nowrap;
  }
  .prog_time.r { text-align: right; }
  .prog_touch {
    position: relative;
    width: 100%;
    padding: 9px 0;
    cursor: pointer;
    -webkit-user-select: none;
    user-select: none;
  }
  .prog_wrap {
    position: relative;
    width: 100%;
    height: 8px;
    background: #2c2745;
    border-radius: 4px;
  }
  #prog_bar {
    width: 0%;
    height: 8px;
    background: #6366f1;
    border-radius: 4px;
    pointer-events: none;
  }
  #prog_thumb {
    position: absolute;
    top: -4px;
    left: 0%;
    width: 16px;
    height: 16px;
    margin-left: -8px;
    border-radius: 8px;
    background: #ffffff;
    box-shadow: 0 1px 6px rgba(0,0,0,0.65);
    pointer-events: none;
    display: none;
  }

  .card.clk_wrap {
    position: relative;
    width: 100%;
    height: 100%;
    background: #000000;
    border: 1px solid #14141c;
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

  td.btn { cursor: pointer; border: 2px solid #1c2030; }
  td.vol  { background: #07090d; border-color: #1a2230; }
  td.app  { background: #07070b; border-color: #1c1c26; }
  td.code { background: #060a12; border-color: #192644; }
  td.game { background: #060c09; border-color: #182c24; }
  td.sys  { background: #100709; border-color: #301a20; }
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
    background: rgba(8, 8, 12, 0.88);
    border: 1px solid rgba(148, 163, 184, 0.16);
    box-shadow: 0 6px 16px rgba(0, 0, 0, 0.48);
    color: #94a3b8;
    font-size: 13px;
    font-weight: bold;
    cursor: pointer;
    padding: 6px 2px;
  }
  td.tab.active {
    background: rgba(24, 22, 46, 0.92);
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
    background: #07090f;
    border: 1px solid #1a2030;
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
  body.compact-h .np_src_seg { height: 32px; padding: 2px; }
  body.compact-h td.np_src_opt { font-size: 12px; }
  body.compact-h #thumb { width: 30px; height: 30px; }
  body.compact-h #song { font-size: 13px; }
  body.compact-h #artist { font-size: 10px; }
  body.compact-h .prog_touch { padding: 4px 0; }
  body.compact-h .np_appvol_card { height: 28px; padding: 2px 6px; }
  body.compact-h .np_vol_mute { width: 34px; height: 22px; }
  body.compact-h .np_vol_track { height: 22px; }
  body.compact-h .val { font-size: 17px; }
  body.compact-h .label, body.compact-h .sub { font-size: 9px; }
  body.compact-h .app_ico, body.compact-h td.btn svg { width: 24px; height: 24px; }
  body.compact-h .card { font-size: 12px; }
  body.compact-h #clk_time { font-size: 56px; }
  body.compact-h #clk_date { font-size: 15px; }
  body.compact-h td.tab { font-size: 11px; }
  body.compact-w .val { font-size: 18px; }
  body.compact-w td.tab { font-size: 11px; }
  body.compact-w table.nav { border-spacing: 4px 2px; }
  body.compact-w #clk_time { font-size: 58px; }
  body.compact-w .vol_mute_btn { width: 44px; }
  body.compact-w .card.volcard { padding: 6px 8px; }
  body.compact-w .card.nowplay { padding: 6px 8px; }
  body.large-scr #clk_time { font-size: 108px; }
  body.large-scr .val { font-size: 26px; }
  body.large-scr .app_ico, body.large-scr td.btn svg { width: 42px; height: 42px; }
  body.large-scr .card { font-size: 16px; }
  body.large-scr td.tab { font-size: 15px; }
  #nowplay_card.np_tight .np_src_bar { margin-bottom: 4px; }
  #nowplay_card.np_tight .np_src_seg { height: 34px; padding: 2px; }
  #nowplay_card.np_tight #thumb_box { width: 32px; height: 32px; }
  #nowplay_card.np_tight .prog_touch { padding: 4px 0; }
  #nowplay_card.np_tight .np_stage { padding: 2px 2px 0 2px; }
  #nowplay_card.np_tight .np_appvol_card { height: 30px; padding: 2px 6px; }
  #nowplay_card.np_tight .np_vol_mute { height: 24px; width: 36px; }
  #nowplay_card.np_tight .np_vol_track { height: 24px; }
  #nowplay_card.np_ultra { padding: 5px 10px; }
  #nowplay_card.np_ultra .np_src_bar { margin-bottom: 2px; }
  #nowplay_card.np_ultra .np_src_seg { height: 26px; padding: 2px; }
  #nowplay_card.np_ultra td.np_src_opt { font-size: 11px; }
  #nowplay_card.np_ultra #thumb_box { width: 24px; height: 24px; }
  #nowplay_card.np_ultra #song { font-size: 13px; }
  #nowplay_card.np_ultra #artist { font-size: 10px; }
  #nowplay_card.np_ultra .prog_touch { padding: 2px 0; }
  #nowplay_card.np_ultra #np_appvol_row { padding-top: 3px; }
  #nowplay_card.np_ultra .np_appvol_card { height: 24px; padding: 1px 5px; }
  #nowplay_card.np_ultra .np_vol_mute { height: 18px; width: 30px; }
  #nowplay_card.np_ultra .np_vol_track { height: 18px; }
</style>
</head>
<body>
<canvas id="wave_cv" style="position:fixed;top:0;left:0;width:100%;height:100%;z-index:0;pointer-events:none;"></canvas>
<table class="shell" id="deck_shell">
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
            <div class="np_src_bar" id="np_src_bar" style="display:none;">
              <div class="np_src_seg">
                <div class="np_src_inner">
                  <div class="np_src_thumb" id="np_src_thumb"></div>
                  <table class="np_src_tbl"><tr id="np_src_row"></tr></table>
                </div>
              </div>
              <div class="np_src_menu" id="np_src_menu"></div>
            </div>
            <div id="np_top_wrap">
              <table class="np_top">
                <tr>
                  <td style="width:48px;">
                    <div id="thumb_box"><img id="thumb" src="" style="display:none;"></div>
                  </td>
                  <td style="max-width:0; width:100%;">
                    <div id="song">Nothing Playing</div>
                    <div id="artist"></div>
                  </td>
                </tr>
              </table>
            </div>
            <div id="np_prog_wrap">
              <table class="prog_tbl">
                <tr>
                  <td class="prog_time" id="prog_cur">0:00</td>
                  <td style="padding:0 6px;">
                    <div class="prog_touch" id="prog_touch">
                      <div class="prog_wrap" id="prog_wrap">
                        <div id="prog_bar"></div>
                        <div id="prog_thumb"></div>
                      </div>
                    </div>
                  </td>
                  <td class="prog_time r" id="prog_dur">0:00</td>
                </tr>
              </table>
            </div>
            <div class="np_stage" id="np_stage">
              <table class="np_float_tbl">
                <tr>
                  <td class="np_first" style="width:16.66%;">
                    <div class="ctrl" onclick="hit('prev')">
                      <div class="ctrl_in">
                        <svg viewBox="0 0 24 24" fill="#e2e8f0"><path d="M6 6h2v12H6zm3.5 6l8.5 6V6z"/></svg>
                      </div>
                    </div>
                  </td>
                  <td style="width:16.67%;">
                    <div class="ctrl" onclick="hit('seek_back')">
                      <div class="ctrl_in">-5s</div>
                    </div>
                  </td>
                  <td style="width:33.34%;">
                    <div class="ctrl primary" id="pp_btn" onclick="hit('play_pause')">
                      <div class="ctrl_in">
                        <svg id="icon_play" viewBox="0 0 24 24" fill="#ffffff"><path d="M8 5v14l11-7z"/></svg>
                        <svg id="icon_pause" viewBox="0 0 24 24" fill="#ffffff" style="display:none;"><path d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>
                      </div>
                    </div>
                  </td>
                  <td style="width:16.67%;">
                    <div class="ctrl" onclick="hit('seek_fwd')">
                      <div class="ctrl_in">+5s</div>
                    </div>
                  </td>
                  <td class="np_last" style="width:16.66%;">
                    <div class="ctrl" onclick="hit('next')">
                      <div class="ctrl_in">
                        <svg viewBox="0 0 24 24" fill="#e2e8f0"><path d="M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z"/></svg>
                      </div>
                    </div>
                  </td>
                </tr>
              </table>
            </div>
            <div id="np_appvol_row" style="padding-top:6px;opacity:0.42;">
              <div class="np_appvol_card">
                <table class="np_av_tbl">
                  <tr>
                    <td style="width:50px; padding-right:8px;">
                      <div class="np_vol_mute" id="np_vol_mute" onclick="toggleAppMute()">
                        <div class="vol_mute_in">
                          <svg id="np_ico_on" viewBox="0 0 24 24" fill="#e2e8f0"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>
                          <svg id="np_ico_off" viewBox="0 0 24 24" fill="#fecaca" style="display:none;"><path d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51C20.63 14.91 21 13.5 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06c1.38-.31 2.63-.95 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z"/></svg>
                        </div>
                      </div>
                    </td>
                    <td style="height:100%;">
                      <div class="np_vol_track" id="np_vol_track">
                        <div class="np_vol_bars" id="np_vol_bars"></div>
                        <div class="np_vol_pct" id="np_vol_pct">App Vol</div>
                      </div>
                    </td>
                  </tr>
                </table>
              </div>
            </div>
          </div>
        </div>
        <div class="deck_row" id="row_volume" style="display:none;">
          <div class="card volcard" id="vol_card">
            <table class="vol_tbl">
              <tr>
                <td style="width:70px; padding-right:12px;">
                  <div class="vol_mute_btn" id="vol_mute_btn" onclick="toggleMute()">
                    <div class="vol_mute_in">
                      <svg id="vol_ico_on" viewBox="0 0 24 24" fill="#e2e8f0"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>
                      <svg id="vol_ico_off" viewBox="0 0 24 24" fill="#fecaca" style="display:none;"><path d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51C20.63 14.91 21 13.5 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06c1.38-.31 2.63-.95 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z"/></svg>
                    </div>
                  </div>
                </td>
                <td style="height:100%;">
                  <div class="vol_track" id="vol_track">
                    <div class="vol_bars" id="vol_bars"></div>
                    <div class="vol_pct" id="vol_pct">50%</div>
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
                  <circle cx="100" cy="100" r="92" fill="#05060a" stroke="#1c2030" stroke-width="4"/>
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
        <div id="media_hub" style="display:none;"></div>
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
<div id="oled_aod" style="position:fixed;top:0;left:0;width:100%;height:100%;background:#000000;z-index:9000;display:none;overflow:hidden;cursor:pointer;">
  <div id="aod_box" style="position:absolute;text-align:center;padding:8px 14px;">
    <div id="aod_time" style="font-size:64px;font-weight:bold;color:#cbd5e1;letter-spacing:2px;line-height:1.05;">00:00</div>
    <div id="aod_date" style="font-size:16px;color:#64748b;margin-top:4px;">--</div>
    <div id="aod_sub" style="font-size:13px;color:#475569;margin-top:8px;max-width:340px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"></div>
  </div>
</div>
<div id="oled_blackout" style="position:fixed;top:0;left:0;width:100%;height:100%;background:#000000;z-index:9500;display:none;cursor:pointer;"></div>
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
var clientId = "";
try {
  clientId = localStorage.getItem("deck_cid") || "";
  if (!clientId) {
    clientId = "d" + Math.floor(Math.random() * 100000000);
    localStorage.setItem("deck_cid", clientId);
  }
} catch (e) {
  clientId = "d" + Math.floor(Math.random() * 100000000);
}
var tabBeforeOffline = "home";
var failCount = 0;
var isOffline = false;
var statusTimer = null;
var pcInfo = null;
var shutdownArmed = false;
var shutdownTimer = null;

var shiftPts = [[0,0],[3,0],[3,3],[0,3],[-3,3],[-3,0],[-3,-3],[0,-3],[3,-3]];
var shiftIdx = 0;
var lastActivityTs = new Date().getTime();
var idleActive = false;
var aodShiftTs = 0;
var offlineSinceTs = 0;
var blackoutActive = false;

function setNativeBrightness(val) {
  try {
    if (window.StartDeckNative && window.StartDeckNative.setScreenBrightness) {
      window.StartDeckNative.setScreenBrightness(val);
    }
  } catch (e) {}
}

function runPixelShift() {
  shiftIdx = (shiftIdx + 1) % shiftPts.length;
  var pt = shiftPts[shiftIdx];
  var sh = document.getElementById("deck_shell");
  if (sh) {
    sh.style.left = pt[0] + "px";
    sh.style.top = pt[1] + "px";
  }
}
setInterval(runPixelShift, 90000);

function positionAodBox() {
  var box = document.getElementById("aod_box");
  if (!box) return;
  var vw = window.innerWidth || document.documentElement.clientWidth || 600;
  var vh = window.innerHeight || document.documentElement.clientHeight || 400;
  var bw = box.offsetWidth || 240;
  var bh = box.offsetHeight || 120;
  var maxX = Math.max(16, vw - bw - 16);
  var maxY = Math.max(20, vh - bh - 20);
  var rx = 16 + Math.floor(Math.random() * Math.max(1, maxX - 16));
  var ry = 20 + Math.floor(Math.random() * Math.max(1, maxY - 20));
  box.style.left = rx + "px";
  box.style.top = ry + "px";
}

function enterIdleMode() {
  if (idleActive || isOffline) return;
  idleActive = true;
  var sv = (layoutCfg && layoutCfg.screensaver) || {};
  var dimOn = (sv.idle_dim !== false);
  var aod = document.getElementById("oled_aod");
  var box = document.getElementById("aod_box");
  if (aod) aod.style.display = "block";
  if (box) box.style.opacity = dimOn ? "0.52" : "0.85";
  if (dimOn) setNativeBrightness(0.05);
  positionAodBox();
  aodShiftTs = new Date().getTime();
}

function exitIdleMode() {
  if (!idleActive) return;
  idleActive = false;
  var aod = document.getElementById("oled_aod");
  if (aod) aod.style.display = "none";
  setNativeBrightness(-1);
}

function enterBlackout() {
  if (blackoutActive) return;
  blackoutActive = true;
  var bo = document.getElementById("oled_blackout");
  if (bo) bo.style.display = "block";
  setNativeBrightness(0.01);
  releaseWakeLock();
}

function exitBlackout() {
  if (!blackoutActive) return;
  blackoutActive = false;
  var bo = document.getElementById("oled_blackout");
  if (bo) bo.style.display = "none";
  setNativeBrightness(-1);
}

function checkOledTimers() {
  var now = new Date().getTime();
  var sv = (layoutCfg && layoutCfg.screensaver) || {};
  if (isOffline) {
    var offMin = (typeof sv.offline_sleep_min === "number") ? sv.offline_sleep_min : 10;
    if (!blackoutActive && offMin > 0 && offlineSinceTs > 0 && (now - offlineSinceTs) >= offMin * 60000) {
      enterBlackout();
    }
    return;
  }
  var idleMin = (typeof sv.idle_timeout === "number") ? sv.idle_timeout : 5;
  if (idleMin <= 0) {
    if (idleActive) exitIdleMode();
    return;
  }
  if (!idleActive && (now - lastActivityTs) >= idleMin * 60000) {
    enterIdleMode();
  } else if (idleActive && (now - aodShiftTs) >= 45000) {
    positionAodBox();
    aodShiftTs = now;
  }
}

function onUserWakeEvent(e) {
  lastActivityTs = new Date().getTime();
  if (blackoutActive) {
    exitBlackout();
    offlineSinceTs = lastActivityTs;
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    return;
  }
  if (idleActive) {
    exitIdleMode();
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
  }
}

if (document.addEventListener) {
  document.addEventListener("touchstart", onUserWakeEvent, true);
  document.addEventListener("mousedown", onUserWakeEvent, true);
  document.addEventListener("keydown", onUserWakeEvent, true);
}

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
  if (id === "__media__" || id === "media") {
    currentTab = "__media__";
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
    if (i === 0) {
      var mtd = document.createElement("td");
      mtd.className = (currentTab === "__media__") ? "tab active" : "tab";
      mtd.id = "tab-__media__";
      mtd.textContent = "Media";
      mtd.onclick = function() { setTab("__media__"); };
      navRow.appendChild(mtd);
    }
  }
}

var activeRows = [];

function setBodyClassFlag(cls, on) {
  var b = document.body;
  if (!b) return;
  var parts = (b.className || "").split(" ");
  var out = [];
  for (var i = 0; i < parts.length; i++) {
    if (parts[i] && parts[i] !== cls) out.push(parts[i]);
  }
  if (on) out.push(cls);
  b.className = out.join(" ");
}

function setElClass(el, cls, on) {
  if (!el) return;
  var parts = (el.className || "").split(" ");
  var out = [];
  for (var i = 0; i < parts.length; i++) {
    if (parts[i] && parts[i] !== cls) out.push(parts[i]);
  }
  if (on) out.push(cls);
  el.className = out.join(" ");
}

function layoutNowPlay() {
  var npRow = document.getElementById("row_nowplay");
  var npCard = document.getElementById("nowplay_card");
  var stage = document.getElementById("np_stage");
  if (!npRow || !npCard || !stage || npRow.style.display === "none") return;
  var cardH = npCard.clientHeight;
  if (cardH <= 0) return;
  setElClass(npCard, "np_tight", cardH < 215 && cardH >= 165);
  setElClass(npCard, "np_ultra", cardH < 165);
  var padV = (cardH < 165) ? 10 : 16;
  var srcEl = document.getElementById("np_src_bar");
  var topEl = document.getElementById("np_top_wrap");
  var progEl = document.getElementById("np_prog_wrap");
  var avEl = document.getElementById("np_appvol_row");
  var fixedH = padV;
  if (srcEl && srcEl.style.display !== "none") fixedH += srcEl.offsetHeight + ((cardH < 165) ? 2 : (cardH < 215 ? 4 : 8));
  if (topEl) fixedH += topEl.offsetHeight;
  if (progEl) fixedH += progEl.offsetHeight;
  if (avEl && avEl.style.display !== "none") fixedH += avEl.offsetHeight;
  var stageH = Math.max(28, cardH - fixedH - 2);
  stage.style.height = stageH + "px";
}

function layoutMediaHub() {
  var hub = document.getElementById("media_hub");
  var area = document.getElementById("main_area");
  if (!hub || !area || currentTab !== "__media__") return;
  var H = area.clientHeight;
  if (H <= 0) return;
  var sp = (layoutCfg && layoutCfg.spacing) ? layoutCfg.spacing : 8;
  var cards = [];
  for (var i = 0; i < hub.children.length; i++) {
    if ((hub.children[i].className || "").indexOf("mh_card") !== -1) cards.push(hub.children[i]);
  }
  var n = cards.length;
  if (n === 0) return;
  var cardH = Math.max(90, Math.floor((H - (n - 1) * sp) / n));
  for (var j = 0; j < n; j++) {
    var c = cards[j];
    c.style.height = ((j === n - 1) ? Math.max(90, H - j * (cardH + sp)) : cardH) + "px";
    c.style.marginBottom = (j < n - 1 ? sp : 0) + "px";
    setElClass(c, "mh_compact", cardH < 215);
    var ch = c.clientHeight;
    var used = (cardH < 215) ? 14 : 22;
    var ctrls = null;
    for (var k = 0; k < c.children.length; k++) {
      var child = c.children[k];
      if ((child.className || "").indexOf("mh_ctrls") !== -1) {
        ctrls = child;
      } else {
        used += child.offsetHeight;
      }
    }
    if (ctrls) {
      ctrls.style.height = Math.max(24, ch - used - 8) + "px";
    }
  }
}

function layoutRows() {
  var vw = window.innerWidth || document.documentElement.clientWidth || 1024;
  var vh = window.innerHeight || document.documentElement.clientHeight || 600;
  var sh = document.getElementById("deck_shell");
  if (sh) sh.style.height = Math.max(200, vh - 16) + "px";
  setBodyClassFlag("compact-h", vh < 520);
  setBodyClassFlag("compact-w", vw < 480);
  setBodyClassFlag("large-scr", vw >= 1200 && vh >= 760);

  var area = document.getElementById("main_area");
  var H = area ? area.clientHeight : 0;
  if (H <= 0) return;
  var sp = (layoutCfg && layoutCfg.spacing) ? layoutCfg.spacing : 8;
  if (currentTab === "__media__") {
    layoutMediaHub();
    return;
  }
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
  layoutNowPlay();
}

window.onresize = function() {
  layoutRows();
  if (srcActiveIdx >= 0) moveSrcThumb(srcActiveIdx);
};

function renderActiveTab() {
  if (!layoutCfg) return;
  var isSv = (currentTab === "__screensaver__");
  var isMedia = (currentTab === "__media__");
  var tab = (isSv || isMedia) ? null : getTabObj(currentTab);
  if (!isSv && !isMedia && !tab) return;
  if (!isSv && !isMedia) currentTab = tab.id;
  renderNav();

  var sp = layoutCfg.spacing || 8;
  var rad = (layoutCfg.radius || 16) + "px";
  var cols = (isSv || isMedia) ? 3 : (tab.cols || 3);

  var statCells = document.getElementById("row_stats").getElementsByTagName("td");
  for (var s = 0; s < statCells.length; s++) {
    if (statCells[s].className.indexOf("stat_gap") !== -1) {
      statCells[s].style.width = sp + "px";
    } else {
      statCells[s].style.borderRadius = rad;
    }
  }
  document.getElementById("nowplay_card").style.borderRadius = rad;
  var npDivs = document.getElementById("row_nowplay").getElementsByTagName("div");
  for (var nd = 0; nd < npDivs.length; nd++) {
    if (npDivs[nd].className && npDivs[nd].className.indexOf("ctrl") !== -1 && npDivs[nd].className.indexOf("ctrl_in") === -1) {
      npDivs[nd].style.borderRadius = rad;
    }
  }
  document.getElementById("vol_card").style.borderRadius = rad;
  document.getElementById("clk_card").style.borderRadius = rad;
  document.getElementById("clk_play_card").style.borderRadius = rad;
  document.getElementById("clk_btn_shutdown").style.borderRadius = rad;
  document.getElementById("clk_btn_wake").style.borderRadius = rad;

  var rStats = document.getElementById("row_stats");
  var rNow = document.getElementById("row_nowplay");
  var rVol = document.getElementById("row_volume");
  var mHub = document.getElementById("media_hub");
  var sv = layoutCfg.screensaver || {};
  rStats.style.display = (!isSv && !isMedia && tab.show_stats) ? "block" : "none";
  rNow.style.display = (!isSv && !isMedia && tab.show_now_playing) ? "block" : "none";
  rVol.style.display = (!isSv && !isMedia && tab.show_volume) ? "block" : "none";
  if (isMedia || !isSv) document.getElementById("row_clock_pwr").style.display = "none";
  document.getElementById("row_clock_main").style.display = isSv ? "block" : "none";
  document.getElementById("row_clock_play").style.display = (isSv && sv.show_player !== false) ? "block" : "none";
  if (mHub) mHub.style.display = isMedia ? "block" : "none";

  var dyn = document.getElementById("dyn_rows");
  dyn.innerHTML = "";
  activeRows = [];
  if (isMedia) {
    renderMediaHub((latestData && latestData.media && latestData.media.all_sessions) || [], true);
    return;
  }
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
  var fVol = tab.show_volume ? getFlex(tab.volume_flex) : 0;
  var tileFlexes = [];
  for (var rf = 0; rf < rowCount; rf++) {
    tileFlexes.push(getFlex(tab.row_flex && tab.row_flex[rf]));
  }

  if (tab.show_stats) activeRows.push({el: rStats, flex: fStats});
  if (tab.show_now_playing) activeRows.push({el: rNow, flex: fNow});
  if (tab.show_volume) activeRows.push({el: rVol, flex: fVol});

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
  x.open("GET", "/layout?t=" + new Date().getTime() + "&cid=" + encodeURIComponent(clientId), true);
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
  var dateStr = days[now.getDay()] + ", " + mons[now.getMonth()] + " " + now.getDate() + " " + now.getFullYear();
  document.getElementById("clk_date").textContent = dateStr;

  var aodT = document.getElementById("aod_time");
  var aodD = document.getElementById("aod_date");
  var aodS = document.getElementById("aod_sub");
  if (aodT) aodT.textContent = timeStr;
  if (aodD) aodD.textContent = dateStr;
  if (aodS) {
    var subTxt = "";
    if (latestData && latestData.media && latestData.media.playing && latestData.media.title) {
      subTxt = latestData.media.title;
    } else if (latestData && latestData.stats && latestData.stats.cpu) {
      subTxt = "CPU " + latestData.stats.cpu.temp + "\u00B0C \u2022 GPU " + latestData.stats.gpu.temp + "\u00B0C";
    }
    aodS.textContent = subTxt;
  }
  checkOledTimers();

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
  var cd = (cmd === "vol_up" || cmd === "vol_down") ? 120 : ((cmd === "seek_back" || cmd === "seek_fwd") ? 150 : 250);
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
  if (cmd === "play_pause" || cmd === "next" || cmd === "prev" || cmd === "seek_back" || cmd === "seek_fwd") {
    setTimeout(updateStatus, 250);
    setTimeout(updateStatus, 700);
  }
}

var VOL_BARS = 24;
var volBarEls = [];
var volLevel = 50;
var volMuted = false;
var volDragging = false;
var volLockUntil = 0;
var volSendTimer = null;
var volPendingSend = null;

function renderVolume(lvl, muted) {
  volLevel = Math.max(0, Math.min(100, Math.round(lvl)));
  volMuted = !!muted;
  var activeCount = (volLevel <= 0) ? 0 : Math.max(1, Math.round((volLevel / 100) * VOL_BARS));
  for (var i = 0; i < volBarEls.length; i++) {
    volBarEls[i].className = (i < activeCount) ? (volMuted ? "vol_bar on muted" : "vol_bar on") : "vol_bar";
  }
  var pct = document.getElementById("vol_pct");
  var btn = document.getElementById("vol_mute_btn");
  var icoOn = document.getElementById("vol_ico_on");
  var icoOff = document.getElementById("vol_ico_off");
  if (pct) pct.textContent = volMuted ? ("Muted (" + volLevel + "%)") : (volLevel + "%");
  if (btn) btn.className = volMuted ? "vol_mute_btn muted" : "vol_mute_btn";
  if (icoOn) icoOn.style.display = volMuted ? "none" : "block";
  if (icoOff) icoOff.style.display = volMuted ? "block" : "none";
}

function postVolume(payload) {
  var x = new XMLHttpRequest();
  x.open("POST", "/api/volume?t=" + new Date().getTime(), true);
  x.setRequestHeader("Content-Type", "application/json");
  x.send(JSON.stringify(payload));
}

function sendVolume(lvl, immediate) {
  volPendingSend = lvl;
  volLockUntil = new Date().getTime() + 700;
  if (immediate) {
    if (volSendTimer) { clearTimeout(volSendTimer); volSendTimer = null; }
    var v = volPendingSend;
    volPendingSend = null;
    postVolume({level: v});
    return;
  }
  if (!volSendTimer) {
    volSendTimer = setTimeout(function() {
      volSendTimer = null;
      if (volPendingSend !== null) {
        var v2 = volPendingSend;
        volPendingSend = null;
        postVolume({level: v2});
      }
    }, 60);
  }
}

function toggleMute() {
  volLockUntil = new Date().getTime() + 700;
  renderVolume(volLevel, !volMuted);
  postVolume({mute: "toggle"});
}

function volPctFromX(clientX) {
  var track = document.getElementById("vol_track");
  if (!track) return volLevel;
  var rect = track.getBoundingClientRect();
  if (!rect || rect.width <= 0) return volLevel;
  var pct = ((clientX - rect.left) / rect.width) * 100;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

function initVolumeSlider() {
  var barsWrap = document.getElementById("vol_bars");
  if (barsWrap) {
    barsWrap.innerHTML = "";
    volBarEls = [];
    for (var i = 0; i < VOL_BARS; i++) {
      var bar = document.createElement("div");
      bar.className = "vol_bar";
      bar.style.left = (i * (100 / VOL_BARS) + 0.5).toFixed(2) + "%";
      bar.style.width = ((100 / VOL_BARS) - 1.0).toFixed(2) + "%";
      bar.style.height = (14 + (i / (VOL_BARS - 1)) * 86).toFixed(1) + "%";
      barsWrap.appendChild(bar);
      volBarEls.push(bar);
    }
    renderVolume(volLevel, volMuted);
  }
  var track = document.getElementById("vol_track");
  if (!track) return;
  function onStart(clientX) {
    volDragging = true;
    var v = volPctFromX(clientX);
    renderVolume(v, v > 0 ? false : volMuted);
    sendVolume(v, false);
  }
  function onMove(clientX) {
    if (!volDragging) return;
    var v = volPctFromX(clientX);
    renderVolume(v, v > 0 ? false : volMuted);
    sendVolume(v, false);
  }
  function onEnd() {
    if (!volDragging) return;
    volDragging = false;
    sendVolume(volLevel, true);
  }
  if (track.addEventListener) {
    track.addEventListener("touchstart", function(e) {
      if (e.preventDefault) e.preventDefault();
      if (e.touches && e.touches.length) onStart(e.touches[0].clientX);
    }, false);
    track.addEventListener("touchmove", function(e) {
      if (e.preventDefault) e.preventDefault();
      if (e.touches && e.touches.length) onMove(e.touches[0].clientX);
    }, false);
    track.addEventListener("touchend", function() { onEnd(); }, false);
    track.addEventListener("touchcancel", function() { onEnd(); }, false);
    track.addEventListener("mousedown", function(e) {
      if (e.preventDefault) e.preventDefault();
      onStart(e.clientX);
    }, false);
    window.addEventListener("mousemove", function(e) {
      if (volDragging) onMove(e.clientX);
    }, false);
    window.addEventListener("mouseup", function() {
      if (volDragging) onEnd();
    }, false);
  }
}

var mediaPos = 0;
var mediaDur = 0;
var seekDragging = false;
var seekLockUntil = 0;
var seekTargetPos = 0;

function fmtTime(sec) {
  var s = Math.max(0, Math.floor(sec || 0));
  var m = Math.floor(s / 60);
  var r = s % 60;
  return m + ":" + (r < 10 ? "0" : "") + r;
}

function renderSeeker(pos, dur, accent) {
  var pb = document.getElementById("prog_bar");
  var th = document.getElementById("prog_thumb");
  var curEl = document.getElementById("prog_cur");
  var durEl = document.getElementById("prog_dur");
  var pct = (dur > 0) ? Math.min(100, Math.max(0, (pos / dur) * 100)) : 0;
  if (pb) {
    if (accent) pb.style.backgroundColor = accent;
    pb.style.width = pct.toFixed(1) + "%";
  }
  if (th) {
    th.style.left = pct.toFixed(1) + "%";
    th.style.display = (dur > 0) ? "block" : "none";
  }
  if (curEl) curEl.textContent = fmtTime(pos);
  if (durEl) durEl.textContent = fmtTime(dur);
}

function postSeek(posSec) {
  var x = new XMLHttpRequest();
  x.open("POST", "/api/seek?t=" + new Date().getTime(), true);
  x.setRequestHeader("Content-Type", "application/json");
  x.send(JSON.stringify({pos: posSec}));
  setTimeout(updateStatus, 250);
  setTimeout(updateStatus, 700);
}

function seekPosFromX(clientX) {
  var wrap = document.getElementById("prog_wrap");
  if (!wrap || mediaDur <= 0) return 0;
  var rect = wrap.getBoundingClientRect();
  if (!rect || rect.width <= 0) return 0;
  var pct = (clientX - rect.left) / rect.width;
  if (pct < 0) pct = 0;
  if (pct > 1) pct = 1;
  return pct * mediaDur;
}

function initMediaSeeker() {
  var touch = document.getElementById("prog_touch");
  if (!touch) return;
  function onStart(clientX) {
    if (mediaDur <= 0) return;
    seekDragging = true;
    seekTargetPos = seekPosFromX(clientX);
    renderSeeker(seekTargetPos, mediaDur, lastAccent);
  }
  function onMove(clientX) {
    if (!seekDragging || mediaDur <= 0) return;
    seekTargetPos = seekPosFromX(clientX);
    renderSeeker(seekTargetPos, mediaDur, lastAccent);
  }
  function onEnd() {
    if (!seekDragging) return;
    seekDragging = false;
    seekLockUntil = new Date().getTime() + 900;
    postSeek(seekTargetPos);
  }
  if (touch.addEventListener) {
    touch.addEventListener("touchstart", function(e) {
      if (e.preventDefault) e.preventDefault();
      if (e.touches && e.touches.length) onStart(e.touches[0].clientX);
    }, false);
    touch.addEventListener("touchmove", function(e) {
      if (e.preventDefault) e.preventDefault();
      if (e.touches && e.touches.length) onMove(e.touches[0].clientX);
    }, false);
    touch.addEventListener("touchend", function() { onEnd(); }, false);
    touch.addEventListener("touchcancel", function() { onEnd(); }, false);
    touch.addEventListener("mousedown", function(e) {
      if (e.preventDefault) e.preventDefault();
      onStart(e.clientX);
    }, false);
    window.addEventListener("mousemove", function(e) {
      if (seekDragging) onMove(e.clientX);
    }, false);
    window.addEventListener("mouseup", function() {
      if (seekDragging) onEnd();
    }, false);
  }
}

var lastSrcSig = "";
var srcMenuOpen = false;
var srcOptEls = [];
var srcActiveIdx = -1;

function moveSrcThumb(idx) {
  srcActiveIdx = idx;
  var th = document.getElementById("np_src_thumb");
  if (!th) return;
  for (var i = 0; i < srcOptEls.length; i++) {
    srcOptEls[i].className = (i === idx) ? "np_src_opt active" : "np_src_opt";
  }
  if (idx < 0 || idx >= srcOptEls.length) {
    th.style.width = "0px";
    return;
  }
  var cell = srcOptEls[idx];
  if (cell.offsetWidth > 0) {
    th.style.left = cell.offsetLeft + "px";
    th.style.width = cell.offsetWidth + "px";
  } else {
    var pct = 100 / Math.max(1, srcOptEls.length);
    th.style.left = (idx * pct).toFixed(2) + "%";
    th.style.width = pct.toFixed(2) + "%";
  }
}

function toggleSrcMenu(ev) {
  if (ev && ev.stopPropagation) ev.stopPropagation();
  srcMenuOpen = !srcMenuOpen;
  var menu = document.getElementById("np_src_menu");
  if (menu) menu.style.display = srcMenuOpen ? "block" : "none";
}

function selectMediaSession(sid, optIdx) {
  srcMenuOpen = false;
  var menu = document.getElementById("np_src_menu");
  if (menu) menu.style.display = "none";
  if (typeof optIdx === "number") moveSrcThumb(optIdx);
  var x = new XMLHttpRequest();
  x.open("POST", "/api/media_session?t=" + new Date().getTime(), true);
  x.setRequestHeader("Content-Type", "application/json");
  x.send(JSON.stringify({id: sid}));
  setTimeout(updateStatus, 150);
  setTimeout(updateStatus, 450);
}

function renderMediaSources(sessions, activeId) {
  var bar = document.getElementById("np_src_bar");
  var rowEl = document.getElementById("np_src_row");
  var menuEl = document.getElementById("np_src_menu");
  if (!bar || !rowEl || !menuEl) return;
  if (!sessions || !sessions.length) {
    lastSrcSig = "";
    srcMenuOpen = false;
    srcOptEls = [];
    srcActiveIdx = -1;
    bar.style.display = "none";
    rowEl.innerHTML = "";
    menuEl.style.display = "none";
    layoutNowPlay();
    return;
  }
  var sig = activeId + "|";
  for (var k = 0; k < sessions.length; k++) {
    sig += sessions[k].id + ":" + sessions[k].name + ":" + (sessions[k].playing ? "1" : "0") + ";";
  }
  if (sig === lastSrcSig) return;
  lastSrcSig = sig;

  bar.style.display = "block";
  rowEl.innerHTML = "";
  menuEl.innerHTML = "";
  srcOptEls = [];

  var inline = [];
  var overflow = [];
  if (sessions.length <= 3) {
    inline = sessions.slice(0);
  } else {
    inline = sessions.slice(0, 3);
    overflow = sessions.slice(3);
    var activeInOverflow = -1;
    for (var oi = 0; oi < overflow.length; oi++) {
      if (overflow[oi].id === activeId) { activeInOverflow = oi; break; }
    }
    if (activeInOverflow !== -1) {
      var displaced = inline[2];
      inline[2] = overflow[activeInOverflow];
      overflow[activeInOverflow] = displaced;
    }
  }

  var activeIdx = 0;
  for (var i = 0; i < inline.length; i++) {
    var s = inline[i];
    if (s.id === activeId) activeIdx = i;
    var td = document.createElement("td");
    td.className = (s.id === activeId) ? "np_src_opt active" : "np_src_opt";
    var dot = document.createElement("span");
    dot.className = s.playing ? "np_src_dot play" : "np_src_dot";
    td.appendChild(dot);
    td.appendChild(document.createTextNode(s.name || "Media"));
    (function(sid, idx) {
      td.onclick = function() { selectMediaSession(sid, idx); };
    })(s.id, i);
    rowEl.appendChild(td);
    srcOptEls.push(td);
  }

  if (overflow.length > 0) {
    var more = document.createElement("td");
    more.className = "np_src_more";
    more.textContent = "+" + overflow.length + " \u25BE";
    more.onclick = function(ev) { toggleSrcMenu(ev); };
    rowEl.appendChild(more);
    for (var j = 0; j < overflow.length; j++) {
      var o = overflow[j];
      var item = document.createElement("div");
      item.className = (o.id === activeId) ? "np_src_item active" : "np_src_item";
      var odot = document.createElement("span");
      odot.className = o.playing ? "np_src_dot play" : "np_src_dot";
      item.appendChild(odot);
      item.appendChild(document.createTextNode(o.name || "Media"));
      (function(sid) {
        item.onclick = function() { selectMediaSession(sid); };
      })(o.id);
      menuEl.appendChild(item);
    }
  } else {
    srcMenuOpen = false;
    menuEl.style.display = "none";
  }

  moveSrcThumb(activeIdx);
  layoutNowPlay();
  setTimeout(function() { moveSrcThumb(activeIdx); layoutNowPlay(); }, 40);
}

var NP_VOL_BARS = 20;
var npVolBarEls = [];
var appVolProc = "";
var appVolLevel = 100;
var appVolMuted = false;
var appVolDragging = false;
var appVolLockUntil = 0;
var appVolSendTimer = null;
var appVolPending = null;

function renderAppVolume(av) {
  var row = document.getElementById("np_appvol_row");
  if (!row) return;
  row.style.display = "";
  var pct = document.getElementById("np_vol_pct");
  var btn = document.getElementById("np_vol_mute");
  var icoOn = document.getElementById("np_ico_on");
  var icoOff = document.getElementById("np_ico_off");
  if (!av || !av.proc) {
    appVolProc = "";
    row.style.opacity = "0.42";
    for (var z = 0; z < npVolBarEls.length; z++) npVolBarEls[z].className = "np_vol_bar";
    if (pct) pct.textContent = "App Vol";
    if (btn) btn.className = "np_vol_mute";
    if (icoOn) icoOn.style.display = "block";
    if (icoOff) icoOff.style.display = "none";
    return;
  }
  row.style.opacity = "1";
  appVolProc = av.proc;
  appVolLevel = Math.max(0, Math.min(100, Math.round(av.level)));
  appVolMuted = !!av.muted;
  var activeCount = (appVolLevel <= 0) ? 0 : Math.max(1, Math.round((appVolLevel / 100) * NP_VOL_BARS));
  for (var i = 0; i < npVolBarEls.length; i++) {
    npVolBarEls[i].className = (i < activeCount) ? (appVolMuted ? "np_vol_bar on muted" : "np_vol_bar on") : "np_vol_bar";
  }
  if (pct) pct.textContent = appVolMuted ? ("Muted (" + appVolLevel + "%)") : (appVolLevel + "%");
  if (btn) btn.className = appVolMuted ? "np_vol_mute muted" : "np_vol_mute";
  if (icoOn) icoOn.style.display = appVolMuted ? "none" : "block";
  if (icoOff) icoOff.style.display = appVolMuted ? "block" : "none";
}

function postAppVolume(payload) {
  var x = new XMLHttpRequest();
  x.open("POST", "/api/app_volume?t=" + new Date().getTime(), true);
  x.setRequestHeader("Content-Type", "application/json");
  x.send(JSON.stringify(payload));
}

function sendAppVolume(lvl, immediate) {
  if (!appVolProc) return;
  appVolPending = lvl;
  appVolLockUntil = new Date().getTime() + 700;
  if (immediate) {
    if (appVolSendTimer) { clearTimeout(appVolSendTimer); appVolSendTimer = null; }
    var v = appVolPending;
    appVolPending = null;
    postAppVolume({proc: appVolProc, level: v});
    return;
  }
  if (!appVolSendTimer) {
    appVolSendTimer = setTimeout(function() {
      appVolSendTimer = null;
      if (appVolPending !== null && appVolProc) {
        var v2 = appVolPending;
        appVolPending = null;
        postAppVolume({proc: appVolProc, level: v2});
      }
    }, 60);
  }
}

function toggleAppMute() {
  if (!appVolProc) return;
  appVolLockUntil = new Date().getTime() + 700;
  renderAppVolume({proc: appVolProc, level: appVolLevel, muted: !appVolMuted});
  postAppVolume({proc: appVolProc, mute: "toggle"});
}

function appVolPctFromX(clientX) {
  var track = document.getElementById("np_vol_track");
  if (!track) return appVolLevel;
  var rect = track.getBoundingClientRect();
  if (!rect || rect.width <= 0) return appVolLevel;
  var pct = ((clientX - rect.left) / rect.width) * 100;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

function initAppVolumeSlider() {
  var barsWrap = document.getElementById("np_vol_bars");
  if (barsWrap) {
    barsWrap.innerHTML = "";
    npVolBarEls = [];
    for (var i = 0; i < NP_VOL_BARS; i++) {
      var bar = document.createElement("div");
      bar.className = "np_vol_bar";
      bar.style.left = (i * (100 / NP_VOL_BARS) + 0.6).toFixed(2) + "%";
      bar.style.width = ((100 / NP_VOL_BARS) - 1.2).toFixed(2) + "%";
      bar.style.height = (18 + (i / (NP_VOL_BARS - 1)) * 82).toFixed(1) + "%";
      barsWrap.appendChild(bar);
      npVolBarEls.push(bar);
    }
  }
  var track = document.getElementById("np_vol_track");
  if (!track) return;
  function onStart(clientX) {
    if (!appVolProc) return;
    appVolDragging = true;
    var v = appVolPctFromX(clientX);
    renderAppVolume({proc: appVolProc, level: v, muted: v > 0 ? false : appVolMuted});
    sendAppVolume(v, false);
  }
  function onMove(clientX) {
    if (!appVolDragging || !appVolProc) return;
    var v = appVolPctFromX(clientX);
    renderAppVolume({proc: appVolProc, level: v, muted: v > 0 ? false : appVolMuted});
    sendAppVolume(v, false);
  }
  function onEnd() {
    if (!appVolDragging) return;
    appVolDragging = false;
    sendAppVolume(appVolLevel, true);
  }
  if (track.addEventListener) {
    track.addEventListener("touchstart", function(e) {
      if (e.preventDefault) e.preventDefault();
      if (e.touches && e.touches.length) onStart(e.touches[0].clientX);
    }, false);
    track.addEventListener("touchmove", function(e) {
      if (e.preventDefault) e.preventDefault();
      if (e.touches && e.touches.length) onMove(e.touches[0].clientX);
    }, false);
    track.addEventListener("touchend", function() { onEnd(); }, false);
    track.addEventListener("touchcancel", function() { onEnd(); }, false);
    track.addEventListener("mousedown", function(e) {
      if (e.preventDefault) e.preventDefault();
      onStart(e.clientX);
    }, false);
    window.addEventListener("mousemove", function(e) {
      if (appVolDragging) onMove(e.clientX);
    }, false);
    window.addEventListener("mouseup", function() {
      if (appVolDragging) onEnd();
    }, false);
  }
}

var lastMhSig = "";
var mhSeekDrag = {};
var mhSeekLock = {};
var mhVolDrag = {};
var mhVolLock = {};
var mhThumbRevs = {};

function postMediaCmd(sid, cmd) {
  var x = new XMLHttpRequest();
  x.open("POST", "/api/media_cmd?t=" + new Date().getTime(), true);
  x.setRequestHeader("Content-Type", "application/json");
  x.send(JSON.stringify({session_id: sid, cmd: cmd}));
  setTimeout(updateStatus, 220);
  setTimeout(updateStatus, 650);
}

function postMediaSeekSid(sid, posSec) {
  var x = new XMLHttpRequest();
  x.open("POST", "/api/seek?t=" + new Date().getTime(), true);
  x.setRequestHeader("Content-Type", "application/json");
  x.send(JSON.stringify({session_id: sid, pos: posSec}));
  setTimeout(updateStatus, 250);
  setTimeout(updateStatus, 700);
}

function updateMhCardSeeker(idx, pos, dur, accent) {
  var bar = document.getElementById("mh_pbar_" + idx);
  var th = document.getElementById("mh_pth_" + idx);
  var cEl = document.getElementById("mh_cur_" + idx);
  var dEl = document.getElementById("mh_dur_" + idx);
  var pct = (dur > 0) ? Math.min(100, Math.max(0, (pos / dur) * 100)) : 0;
  if (bar) {
    if (accent) bar.style.backgroundColor = accent;
    bar.style.width = pct.toFixed(1) + "%";
  }
  if (th) {
    th.style.left = pct.toFixed(1) + "%";
    th.style.display = (dur > 0) ? "block" : "none";
  }
  if (cEl) cEl.textContent = fmtTime(pos);
  if (dEl) dEl.textContent = fmtTime(dur);
}

function updateMhCardVol(idx, av) {
  var row = document.getElementById("mh_avrow_" + idx);
  if (!row) return;
  if (!av || !av.proc) {
    row.style.display = "none";
    return;
  }
  row.style.display = "block";
  var lvl = Math.max(0, Math.min(100, Math.round(av.level)));
  var muted = !!av.muted;
  var bars = document.getElementById("mh_vbars_" + idx);
  if (bars) {
    var ch = bars.children;
    var act = (lvl <= 0) ? 0 : Math.max(1, Math.round((lvl / 100) * ch.length));
    for (var i = 0; i < ch.length; i++) {
      ch[i].className = (i < act) ? (muted ? "np_vol_bar on muted" : "np_vol_bar on") : "np_vol_bar";
    }
  }
  var pct = document.getElementById("mh_vpct_" + idx);
  var btn = document.getElementById("mh_vmute_" + idx);
  var onI = document.getElementById("mh_von_" + idx);
  var offI = document.getElementById("mh_voff_" + idx);
  if (pct) pct.textContent = muted ? ("Muted (" + lvl + "%)") : (lvl + "%");
  if (btn) btn.className = muted ? "np_vol_mute muted" : "np_vol_mute";
  if (onI) onI.style.display = muted ? "none" : "block";
  if (offI) offI.style.display = muted ? "block" : "none";
}

function bindMhCardEvents(idx, sid, proc, durVal, accentVal, lvlVal, mutedVal) {
  var touch = document.getElementById("mh_ptouch_" + idx);
  var wrap = document.getElementById("mh_pwrap_" + idx);
  if (touch && wrap) {
    var dragPos = 0;
    function sPos(cx) {
      var d = parseFloat(touch.getAttribute("data-dur") || "0") || 0;
      if (d <= 0) return 0;
      var r = wrap.getBoundingClientRect();
      if (!r || r.width <= 0) return 0;
      var p = (cx - r.left) / r.width;
      if (p < 0) p = 0;
      if (p > 1) p = 1;
      return p * d;
    }
    function sStart(cx) {
      var d = parseFloat(touch.getAttribute("data-dur") || "0") || 0;
      if (d <= 0) return;
      mhSeekDrag[sid] = true;
      dragPos = sPos(cx);
      updateMhCardSeeker(idx, dragPos, d, touch.getAttribute("data-acc") || "#6366f1");
    }
    function sMove(cx) {
      if (!mhSeekDrag[sid]) return;
      var d = parseFloat(touch.getAttribute("data-dur") || "0") || 0;
      dragPos = sPos(cx);
      updateMhCardSeeker(idx, dragPos, d, touch.getAttribute("data-acc") || "#6366f1");
    }
    function sEnd() {
      if (!mhSeekDrag[sid]) return;
      mhSeekDrag[sid] = false;
      mhSeekLock[sid] = new Date().getTime() + 900;
      postMediaSeekSid(sid, dragPos);
    }
    if (touch.addEventListener) {
      touch.addEventListener("touchstart", function(e) { if (e.preventDefault) e.preventDefault(); if (e.touches && e.touches.length) sStart(e.touches[0].clientX); }, false);
      touch.addEventListener("touchmove", function(e) { if (e.preventDefault) e.preventDefault(); if (e.touches && e.touches.length) sMove(e.touches[0].clientX); }, false);
      touch.addEventListener("touchend", function() { sEnd(); }, false);
      touch.addEventListener("touchcancel", function() { sEnd(); }, false);
      touch.addEventListener("mousedown", function(e) { if (e.preventDefault) e.preventDefault(); sStart(e.clientX); }, false);
      window.addEventListener("mousemove", function(e) { if (mhSeekDrag[sid]) sMove(e.clientX); }, false);
      window.addEventListener("mouseup", function() { if (mhSeekDrag[sid]) sEnd(); }, false);
    }
  }

  var vtrack = document.getElementById("mh_vtrack_" + idx);
  if (vtrack) {
    var vTimer = null;
    var vPend = null;
    function vFromX(cx) {
      var r = vtrack.getBoundingClientRect();
      if (!r || r.width <= 0) return 100;
      return Math.max(0, Math.min(100, Math.round(((cx - r.left) / r.width) * 100)));
    }
    function vSend(lvl, imm) {
      var pr = vtrack.getAttribute("data-proc") || "";
      if (!pr) return;
      vPend = lvl;
      mhVolLock[sid] = new Date().getTime() + 700;
      if (imm) {
        if (vTimer) { clearTimeout(vTimer); vTimer = null; }
        var vv = vPend; vPend = null;
        postAppVolume({proc: pr, level: vv});
        return;
      }
      if (!vTimer) {
        vTimer = setTimeout(function() {
          vTimer = null;
          if (vPend !== null) {
            var vv2 = vPend; vPend = null;
            postAppVolume({proc: pr, level: vv2});
          }
        }, 60);
      }
    }
    function vStart(cx) {
      var pr = vtrack.getAttribute("data-proc") || "";
      if (!pr) return;
      mhVolDrag[sid] = true;
      var v = vFromX(cx);
      vtrack.setAttribute("data-lvl", String(v));
      updateMhCardVol(idx, {proc: pr, level: v, muted: false});
      vSend(v, false);
    }
    function vMove(cx) {
      if (!mhVolDrag[sid]) return;
      var pr = vtrack.getAttribute("data-proc") || "";
      var v = vFromX(cx);
      vtrack.setAttribute("data-lvl", String(v));
      updateMhCardVol(idx, {proc: pr, level: v, muted: false});
      vSend(v, false);
    }
    function vEnd() {
      if (!mhVolDrag[sid]) return;
      mhVolDrag[sid] = false;
      var v = parseInt(vtrack.getAttribute("data-lvl") || "100", 10);
      vSend(isNaN(v) ? 100 : v, true);
    }
    if (vtrack.addEventListener) {
      vtrack.addEventListener("touchstart", function(e) { if (e.preventDefault) e.preventDefault(); if (e.touches && e.touches.length) vStart(e.touches[0].clientX); }, false);
      vtrack.addEventListener("touchmove", function(e) { if (e.preventDefault) e.preventDefault(); if (e.touches && e.touches.length) vMove(e.touches[0].clientX); }, false);
      vtrack.addEventListener("touchend", function() { vEnd(); }, false);
      vtrack.addEventListener("touchcancel", function() { vEnd(); }, false);
      vtrack.addEventListener("mousedown", function(e) { if (e.preventDefault) e.preventDefault(); vStart(e.clientX); }, false);
      window.addEventListener("mousemove", function(e) { if (mhVolDrag[sid]) vMove(e.clientX); }, false);
      window.addEventListener("mouseup", function() { if (mhVolDrag[sid]) vEnd(); }, false);
    }
  }

  var btnPrev = document.getElementById("mh_prev_" + idx);
  var btnSb = document.getElementById("mh_sb_" + idx);
  var btnPp = document.getElementById("mh_pp_" + idx);
  var btnSf = document.getElementById("mh_sf_" + idx);
  var btnNext = document.getElementById("mh_next_" + idx);
  var btnMute = document.getElementById("mh_vmute_" + idx);
  if (btnPrev) btnPrev.onclick = function() { postMediaCmd(sid, "prev"); };
  if (btnSb) btnSb.onclick = function() { postMediaCmd(sid, "seek_back"); };
  if (btnPp) btnPp.onclick = function() { postMediaCmd(sid, "play_pause"); };
  if (btnSf) btnSf.onclick = function() { postMediaCmd(sid, "seek_fwd"); };
  if (btnNext) btnNext.onclick = function() { postMediaCmd(sid, "next"); };
  if (btnMute) btnMute.onclick = function() { toggleMhAppMute(idx, sid); };
}

function toggleMhAppMute(idx, sid) {
  var vt = document.getElementById("mh_vtrack_" + idx);
  if (!vt) return;
  var pr = vt.getAttribute("data-proc") || "";
  if (!pr) return;
  var curM = (vt.getAttribute("data-muted") === "1");
  var lvl = parseInt(vt.getAttribute("data-lvl") || "100", 10) || 100;
  vt.setAttribute("data-muted", curM ? "0" : "1");
  mhVolLock[sid] = new Date().getTime() + 700;
  updateMhCardVol(idx, {proc: pr, level: lvl, muted: !curM});
  postAppVolume({proc: pr, mute: "toggle"});
}

function renderMediaHub(list, forceRebuild) {
  var hub = document.getElementById("media_hub");
  if (!hub) return;
  var rad = (layoutCfg && layoutCfg.radius ? layoutCfg.radius : 16) + "px";
  if (!list || !list.length) {
    lastMhSig = "";
    hub.innerHTML = '<div class="mh_empty" style="border-radius:' + rad + ';">No active media players on PC</div>';
    return;
  }
  var sig = "";
  for (var k = 0; k < list.length; k++) sig += list[k].id + "|";
  if (forceRebuild || sig !== lastMhSig) {
    lastMhSig = sig;
    mhThumbRevs = {};
    var html = "";
    for (var i = 0; i < list.length; i++) {
      var s = list[i];
      var barsHtml = "";
      for (var b = 0; b < NP_VOL_BARS; b++) {
        var l = (b * (100 / NP_VOL_BARS) + 0.6).toFixed(2);
        var w = ((100 / NP_VOL_BARS) - 1.2).toFixed(2);
        var ht = (18 + (b / (NP_VOL_BARS - 1)) * 82).toFixed(1);
        barsHtml += '<div class="np_vol_bar" style="left:' + l + '%;width:' + w + '%;height:' + ht + '%;"></div>';
      }
      html += '<div class="mh_card" id="mh_card_' + i + '" style="border-radius:' + rad + ';">'
        + '<div class="mh_hdr"><span class="mh_badge"><span class="np_src_dot" id="mh_dot_' + i + '"></span><span id="mh_name_' + i + '"></span></span></div>'
        + '<table class="np_top"><tr><td style="width:48px;"><img id="mh_thumb_' + i + '" style="width:44px;height:44px;border-radius:10px;background:#2b2540;display:none;"></td>'
        + '<td style="max-width:0;width:100%;"><div id="mh_song_' + i + '" style="font-size:16px;font-weight:bold;color:#f8fafc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:10px;"></div>'
        + '<div id="mh_art_' + i + '" style="font-size:12px;color:#cbd5e1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:10px;margin-top:2px;"></div></td></tr></table>'
        + '<table class="prog_tbl"><tr><td class="prog_time" id="mh_cur_' + i + '">0:00</td><td style="padding:0 6px;">'
        + '<div class="prog_touch" id="mh_ptouch_' + i + '"><div class="prog_wrap" id="mh_pwrap_' + i + '"><div id="mh_pbar_' + i + '" style="width:0%;height:8px;background:#6366f1;border-radius:4px;pointer-events:none;"></div>'
        + '<div id="mh_pth_' + i + '" style="position:absolute;top:-4px;left:0%;width:16px;height:16px;margin-left:-8px;border-radius:8px;background:#ffffff;box-shadow:0 1px 6px rgba(0,0,0,0.65);pointer-events:none;display:none;"></div></div></div>'
        + '</td><td class="prog_time r" id="mh_dur_' + i + '">0:00</td></tr></table>'
        + '<div class="mh_ctrls"><table class="np_float_tbl"><tr>'
        + '<td class="np_first" style="width:16.66%;"><div class="ctrl" id="mh_prev_' + i + '" style="border-radius:' + rad + ';"><div class="ctrl_in"><svg viewBox="0 0 24 24" fill="#e2e8f0"><path d="M6 6h2v12H6zm3.5 6l8.5 6V6z"/></svg></div></div></td>'
        + '<td style="width:16.67%;"><div class="ctrl" id="mh_sb_' + i + '" style="border-radius:' + rad + ';"><div class="ctrl_in">-5s</div></div></td>'
        + '<td style="width:33.34%;"><div class="ctrl primary" id="mh_pp_' + i + '" style="border-radius:' + rad + ';"><div class="ctrl_in">'
        + '<svg id="mh_play_' + i + '" viewBox="0 0 24 24" fill="#ffffff"><path d="M8 5v14l11-7z"/></svg>'
        + '<svg id="mh_pause_' + i + '" viewBox="0 0 24 24" fill="#ffffff" style="display:none;"><path d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg></div></div></td>'
        + '<td style="width:16.67%;"><div class="ctrl" id="mh_sf_' + i + '" style="border-radius:' + rad + ';"><div class="ctrl_in">+5s</div></div></td>'
        + '<td class="np_last" style="width:16.66%;"><div class="ctrl" id="mh_next_' + i + '" style="border-radius:' + rad + ';"><div class="ctrl_in"><svg viewBox="0 0 24 24" fill="#e2e8f0"><path d="M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z"/></svg></div></div></td>'
        + '</tr></table></div>'
        + '<div id="mh_avrow_' + i + '" style="display:none;padding-top:6px;"><div class="np_appvol_card"><table class="np_av_tbl"><tr>'
        + '<td style="width:50px;padding-right:8px;"><div class="np_vol_mute" id="mh_vmute_' + i + '"><div class="vol_mute_in">'
        + '<svg id="mh_von_' + i + '" viewBox="0 0 24 24" fill="#e2e8f0"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>'
        + '<svg id="mh_voff_' + i + '" viewBox="0 0 24 24" fill="#fecaca" style="display:none;"><path d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51C20.63 14.91 21 13.5 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06c1.38-.31 2.63-.95 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z"/></svg>'
        + '</div></div></td><td style="height:100%;"><div class="np_vol_track" id="mh_vtrack_' + i + '"><div class="np_vol_bars" id="mh_vbars_' + i + '">' + barsHtml + '</div><div class="np_vol_pct" id="mh_vpct_' + i + '">100%</div></div></td></tr></table></div></div>'
        + '</div>';
    }
    hub.innerHTML = html;
    for (var j = 0; j < list.length; j++) {
      var sj = list[j];
      bindMhCardEvents(j, sj.id, sj.app_vol ? sj.app_vol.proc : "", sj.dur || 0, sj.accent || "#6366f1", sj.app_vol ? sj.app_vol.level : 100, sj.app_vol ? sj.app_vol.muted : false);
    }
  }

  var nowMs = new Date().getTime();
  for (var m = 0; m < list.length; m++) {
    var item = list[m];
    var sid = item.id;
    var acc = item.accent || "#6366f1";
    var card = document.getElementById("mh_card_" + m);
    if (card) card.style.borderColor = acc;
    var dot = document.getElementById("mh_dot_" + m);
    if (dot) dot.className = item.playing ? "np_src_dot play" : "np_src_dot";
    var nm = document.getElementById("mh_name_" + m);
    if (nm) nm.textContent = item.name || "Media";
    var sg = document.getElementById("mh_song_" + m);
    if (sg) sg.textContent = item.title || "Nothing Playing";
    var ar = document.getElementById("mh_art_" + m);
    if (ar) ar.textContent = item.artist || "";
    var im = document.getElementById("mh_thumb_" + m);
    if (im) {
      if (item.has_thumb) {
        if (mhThumbRevs[sid] !== item.thumb_rev) {
          mhThumbRevs[sid] = item.thumb_rev;
          im.src = "/thumb?sid=" + encodeURIComponent(sid) + "&v=" + item.thumb_rev;
        }
        im.style.display = "block";
      } else {
        im.style.display = "none";
      }
    }
    var pp = document.getElementById("mh_pp_" + m);
    if (pp) { pp.style.backgroundColor = acc; pp.style.borderColor = acc; }
    var plI = document.getElementById("mh_play_" + m);
    var psI = document.getElementById("mh_pause_" + m);
    if (plI) plI.style.display = item.playing ? "none" : "block";
    if (psI) psI.style.display = item.playing ? "block" : "none";

    var pt = document.getElementById("mh_ptouch_" + m);
    if (pt) { pt.setAttribute("data-dur", String(item.dur || 0)); pt.setAttribute("data-acc", acc); }
    if (!mhSeekDrag[sid] && nowMs >= (mhSeekLock[sid] || 0)) {
      updateMhCardSeeker(m, item.pos || 0, item.dur || 0, acc);
    }
    var vt = document.getElementById("mh_vtrack_" + m);
    if (vt && item.app_vol && item.app_vol.proc) {
      vt.setAttribute("data-proc", item.app_vol.proc);
      if (!mhVolDrag[sid] && nowMs >= (mhVolLock[sid] || 0)) {
        vt.setAttribute("data-lvl", String(item.app_vol.level));
        vt.setAttribute("data-muted", item.app_vol.muted ? "1" : "0");
      }
    } else if (vt) {
      vt.setAttribute("data-proc", "");
    }
    if (!mhVolDrag[sid] && nowMs >= (mhVolLock[sid] || 0)) {
      updateMhCardVol(m, item.app_vol || null);
    }
  }
  layoutMediaHub();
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
  offlineSinceTs = new Date().getTime();
  if (idleActive) exitIdleMode();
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
          offlineSinceTs = 0;
          if (blackoutActive) exitBlackout();
          setNativeBrightness(-1);
          lastActivityTs = new Date().getTime();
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
        renderMediaSources(m.sessions || [], m.session_id || "");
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
        var nowMs = new Date().getTime();
        mediaDur = m.dur || 0;
        mediaPos = m.pos || 0;
        if (!seekDragging && nowMs >= seekLockUntil) {
          renderSeeker(mediaPos, mediaDur, accent);
        }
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
        if (d.volume && !volDragging && nowMs >= volLockUntil) {
          renderVolume(d.volume.level, d.volume.muted);
        }
        if (!appVolDragging && nowMs >= appVolLockUntil) {
          renderAppVolume(m.app_vol || null);
        }
        if (currentTab === "__media__") {
          renderMediaHub(m.all_sessions || [], false);
        }
      } catch (e) {}
      scheduleStatus(600);
    }
  };
  var vw = window.innerWidth || document.documentElement.clientWidth || 0;
  var vh = window.innerHeight || document.documentElement.clientHeight || 0;
  var isAppFlag = (window.StartDeckNative && window.StartDeckNative.isApp && window.StartDeckNative.isApp()) ? "1" : "0";
  var devName = "";
  try {
    if (window.StartDeckNative && window.StartDeckNative.getDeviceName) {
      devName = window.StartDeckNative.getDeviceName() || "";
    }
  } catch (eDn) {}
  var q = "/status?t=" + new Date().getTime() + "&w=" + vw + "&h=" + vh + "&app=" + isAppFlag + "&tab=" + encodeURIComponent(currentTab || "home") + "&cid=" + encodeURIComponent(clientId) + (devName ? ("&dn=" + encodeURIComponent(devName)) : "");
  x.open("GET", q, true);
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
  if (!waveEnabled() || idleActive || blackoutActive) {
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
initVolumeSlider();
initAppVolumeSlider();
initMediaSeeker();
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

    def _public_layout_locked(self, cid=""):
        src = CONFIG
        if cid:
            dev = (CONFIG.get("devices") or {}).get(cid)
            if isinstance(dev, dict) and dev.get("custom") and isinstance(dev.get("layout"), dict):
                src = dev["layout"]
        return {
            "spacing": src.get("spacing", 8),
            "radius": src.get("radius", 16),
            "wave_bg": bool(src.get("wave_bg", True)),
            "screensaver": src.get("screensaver", default_config()["screensaver"]),
            "tabs": src.get("tabs", []),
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
            cid = ""
            try:
                qs = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
                cid = (qs.get("cid") or [""])[0][:64]
            except Exception:
                cid = ""
            with CONFIG_LOCK:
                layout = self._public_layout_locked(cid)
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
        elif self.path.startswith("/api/devices"):
            if not self._is_local():
                self._send_bytes(403, "application/json", b'{"ok":false,"error":"Localhost only"}')
                return
            now_ts = time.time()
            with DEVICES_LOCK:
                live_map = {k: dict(v) for k, v in CONNECTED_DEVICES.items() if now_ts - v.get("last_seen", 0) <= 15.0}
            with CONFIG_LOCK:
                saved_map = {k: dict(v) for k, v in (CONFIG.get("devices") or {}).items()}
            merged = []
            seen_ids = set()
            for k, lv in live_map.items():
                sv = saved_map.get(k) or {}
                merged.append({
                    "id": k,
                    "name": sv.get("name") or lv.get("name") or "Device",
                    "w": lv.get("w") or sv.get("w") or 1024,
                    "h": lv.get("h") or sv.get("h") or 600,
                    "ip": lv.get("ip") or sv.get("ip") or "",
                    "app": bool(lv.get("app", sv.get("app", False))),
                    "tab": lv.get("tab") or "home",
                    "online": True,
                    "custom": bool(sv.get("custom", False)),
                    "last_seen": lv.get("last_seen", 0),
                })
                seen_ids.add(k)
            for k, sv in saved_map.items():
                if k in seen_ids:
                    continue
                merged.append({
                    "id": k,
                    "name": sv.get("name") or "Device",
                    "w": sv.get("w") or 1024,
                    "h": sv.get("h") or 600,
                    "ip": sv.get("ip") or "",
                    "app": bool(sv.get("app", False)),
                    "tab": "home",
                    "online": False,
                    "custom": bool(sv.get("custom", False)),
                    "last_seen": 0,
                })
            merged.sort(key=lambda d: (0 if d["online"] else 1, -d["last_seen"], d["name"].lower()))
            self._send_bytes(200, "application/json", json.dumps({"devices": merged}).encode("utf-8"))
        elif self.path.startswith("/audio"):
            with STATE_LOCK:
                aud = list(STATE.get("audio") or [0] * 32)
            self._send_bytes(200, "application/json", json.dumps({"b": aud}).encode("utf-8"))
        elif self.path.startswith("/status"):
            try:
                qs = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
                dw = int((qs.get("w") or ["0"])[0])
                dh = int((qs.get("h") or ["0"])[0])
                if dw > 0 and dh > 0:
                    is_app = (qs.get("app") or ["0"])[0] == "1"
                    cid = (qs.get("cid") or [""])[0][:24]
                    tab_now = (qs.get("tab") or ["home"])[0][:32]
                    dn = (qs.get("dn") or [""])[0].strip()[:40]
                    ip = self.client_address[0]
                    dev_key = cid if cid else ip
                    ua = self.headers.get("User-Agent", "")
                    cls_name = dn if dn else _classify_device(ua, is_app)
                    with DEVICES_LOCK:
                        CONNECTED_DEVICES[dev_key] = {
                            "id": dev_key,
                            "ip": ip,
                            "name": cls_name,
                            "w": dw,
                            "h": dh,
                            "app": is_app,
                            "tab": tab_now,
                            "last_seen": time.time(),
                        }
                    with CONFIG_LOCK:
                        devs = CONFIG.setdefault("devices", {})
                        ex = devs.get(dev_key)
                        if not isinstance(ex, dict):
                            devs[dev_key] = {
                                "id": dev_key,
                                "name": cls_name,
                                "w": dw,
                                "h": dh,
                                "ip": ip,
                                "app": is_app,
                                "custom": False,
                                "layout": None,
                            }
                            _save_config_locked()
                        else:
                            need_upgrade = bool(dn and ex.get("name") in ("", "Device", "Android App", "Android Browser"))
                            if need_upgrade or ex.get("w") != dw or ex.get("h") != dh or ex.get("ip") != ip or ex.get("app") != is_app:
                                if need_upgrade:
                                    ex["name"] = dn
                                ex["w"] = dw
                                ex["h"] = dh
                                ex["ip"] = ip
                                ex["app"] = is_app
                                _save_config_locked()
            except Exception:
                pass
            with STATE_LOCK:
                media_copy = dict(STATE["media"])
                if media_copy.get("playing") and media_copy.get("dur", 0) > 0 and _media_pos_ts > 0:
                    elapsed = max(0.0, time.monotonic() - _media_pos_ts)
                    media_copy["pos"] = round(min(media_copy["dur"], media_copy["pos"] + elapsed), 1)
                if _media_pos_ts > 0 and media_copy.get("all_sessions"):
                    elapsed_all = max(0.0, time.monotonic() - _media_pos_ts)
                    adv = []
                    for s_item in media_copy["all_sessions"]:
                        sc = dict(s_item)
                        if sc.get("playing") and sc.get("dur", 0) > 0:
                            sc["pos"] = round(min(sc["dur"], sc["pos"] + elapsed_all), 1)
                        adv.append(sc)
                    media_copy["all_sessions"] = adv
                payload = {
                    "boot": STATE["boot"],
                    "stats": STATE["stats"],
                    "media": media_copy,
                    "weather": STATE["weather"],
                    "volume": dict(STATE["volume"]),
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
            tb = b""
            if "sid=" in self.path:
                try:
                    qs = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
                    sid = (qs.get("sid") or [""])[0]
                    if sid:
                        with STATE_LOCK:
                            tb = (_session_thumbs.get(sid) or {}).get("bytes") or b""
                except Exception:
                    tb = b""
            if not tb:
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
        elif self.path.startswith("/api/devices/delete"):
            if not self._is_local():
                self._send_bytes(403, "application/json", b'{"ok":false,"error":"Localhost only"}')
                return
            body = self._read_json_body(1024)
            if body is None or not isinstance(body, dict):
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid JSON"}')
                return
            dev_id = str(body.get("id") or "").strip()
            with DEVICES_LOCK:
                CONNECTED_DEVICES.pop(dev_id, None)
            with CONFIG_LOCK:
                (CONFIG.get("devices") or {}).pop(dev_id, None)
                CONFIG_REV += 1
                _save_config_locked()
            self._send_bytes(200, "application/json", b'{"ok":true}')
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
        elif self.path.startswith("/api/volume"):
            body = self._read_json_body(1024)
            if body is None or not isinstance(body, dict):
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid JSON"}')
                return
            if "level" in body:
                try:
                    lvl = max(0, min(100, int(round(float(body["level"])))))
                except Exception:
                    self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid level"}')
                    return
                with STATE_LOCK:
                    vol = dict(STATE.get("volume") or {"level": 50, "muted": False})
                    vol["level"] = lvl
                    if lvl > 0:
                        vol["muted"] = False
                    STATE["volume"] = vol
                _send_audio_cmd(f"VOL {lvl}")
            if "mute" in body:
                m_val = body["mute"]
                if m_val == "toggle":
                    with STATE_LOCK:
                        vol = dict(STATE.get("volume") or {"level": 50, "muted": False})
                        vol["muted"] = not bool(vol.get("muted", False))
                        STATE["volume"] = vol
                    _send_audio_cmd("MUTE")
                else:
                    m_bool = bool(m_val)
                    with STATE_LOCK:
                        vol = dict(STATE.get("volume") or {"level": 50, "muted": False})
                        vol["muted"] = m_bool
                        STATE["volume"] = vol
                    _send_audio_cmd("MUTE 1" if m_bool else "MUTE 0")
            with STATE_LOCK:
                vol_out = dict(STATE["volume"])
            self._send_bytes(200, "application/json", json.dumps({"ok": True, "volume": vol_out}).encode("utf-8"))
        elif self.path.startswith("/api/seek"):
            global _media_pos_ts, _pending_seek, _pending_seek_abs, _pending_seek_sid
            if not MEDIA_OK:
                self._send_bytes(200, "application/json", b'{"ok":false,"error":"Media control not available"}')
                return
            body = self._read_json_body(1024)
            if body is None or not isinstance(body, dict):
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid JSON"}')
                return
            target_sid = str(body.get("session_id") or "").strip()
            with STATE_LOCK:
                m_cur = STATE.get("media") or {}
                dur = float(m_cur.get("dur") or 0.0)
                if target_sid and m_cur.get("all_sessions"):
                    for s_it in m_cur["all_sessions"]:
                        if s_it.get("id") == target_sid:
                            dur = float(s_it.get("dur") or 0.0)
                            break
            try:
                if "pos" in body:
                    target_pos = float(body["pos"])
                elif "pct" in body:
                    pct = max(0.0, min(100.0, float(body["pct"])))
                    target_pos = (dur * pct / 100.0) if dur > 0 else 0.0
                else:
                    self._send_bytes(400, "application/json", b'{"ok":false,"error":"Missing pos or pct"}')
                    return
            except Exception:
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid seek value"}')
                return
            if dur > 0:
                target_pos = max(0.0, min(dur, target_pos))
            else:
                target_pos = max(0.0, target_pos)
            with STATE_LOCK:
                if not target_sid or target_sid == STATE["media"].get("session_id"):
                    STATE["media"]["pos"] = round(target_pos, 1)
                if target_sid and STATE["media"].get("all_sessions"):
                    for s_it in STATE["media"]["all_sessions"]:
                        if s_it.get("id") == target_sid:
                            s_it["pos"] = round(target_pos, 1)
                _media_pos_ts = time.monotonic()
            with _seek_lock:
                _pending_seek_abs = target_pos
                _pending_seek = 0.0
                _pending_seek_sid = target_sid
            _wake_event.set()
            self._send_bytes(200, "application/json", json.dumps({"ok": True, "pos": round(target_pos, 1)}).encode("utf-8"))
        elif self.path.startswith("/api/media_cmd"):
            body = self._read_json_body(1024)
            if body is None or not isinstance(body, dict):
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid JSON"}')
                return
            cmd = str(body.get("cmd") or "").strip()
            sid = str(body.get("session_id") or "").strip()
            if cmd in ("prev", "play_pause", "next"):
                if not MEDIA_OK:
                    self._send_bytes(200, "application/json", b'{"ok":false,"error":"Media control not available"}')
                    return
                with _media_ctrl_lock:
                    _pending_media_cmds.append((cmd, sid))
                _wake_event.set()
                self._send_bytes(200, "application/json", b'{"ok":true}')
            elif cmd in ("seek_back", "seek_fwd"):
                if not MEDIA_OK:
                    self._send_bytes(200, "application/json", b'{"ok":false,"error":"Media control not available"}')
                    return
                delta = -5.0 if cmd == "seek_back" else 5.0
                with _seek_lock:
                    _pending_seek += delta
                    _pending_seek_sid = sid
                _wake_event.set()
                self._send_bytes(200, "application/json", b'{"ok":true}')
            else:
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Unknown media cmd"}')
        elif self.path.startswith("/api/media_session"):
            global _selected_session_id
            body = self._read_json_body(1024)
            if body is None or not isinstance(body, dict):
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid JSON"}')
                return
            sid = str(body.get("id") or "").strip()
            with _media_ctrl_lock:
                _selected_session_id = sid
            _session_changed.set()
            _media_dirty.set()
            _wake_event.set()
            self._send_bytes(200, "application/json", json.dumps({"ok": True, "session_id": sid}).encode("utf-8"))
        elif self.path.startswith("/api/app_volume"):
            body = self._read_json_body(1024)
            if body is None or not isinstance(body, dict):
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid JSON"}')
                return
            proc = str(body.get("proc") or "").strip().lower()
            if not proc or any(c in proc for c in ("\r", "\n")):
                self._send_bytes(400, "application/json", b'{"ok":false,"error":"Missing proc"}')
                return
            if "level" in body:
                try:
                    lvl = max(0, min(100, int(round(float(body["level"])))))
                except Exception:
                    self._send_bytes(400, "application/json", b'{"ok":false,"error":"Invalid level"}')
                    return
                with STATE_LOCK:
                    av_map = dict(STATE.get("app_volumes") or {})
                    cur = dict(av_map.get(proc) or {"level": 100, "muted": False, "active": False})
                    cur["level"] = lvl
                    if lvl > 0:
                        cur["muted"] = False
                    av_map[proc] = cur
                    STATE["app_volumes"] = av_map
                _send_audio_cmd(f"APPVOL {proc} {lvl}")
            if "mute" in body:
                m_val = body["mute"]
                if m_val == "toggle":
                    with STATE_LOCK:
                        av_map = dict(STATE.get("app_volumes") or {})
                        cur = dict(av_map.get(proc) or {"level": 100, "muted": False, "active": False})
                        cur["muted"] = not bool(cur.get("muted", False))
                        av_map[proc] = cur
                        STATE["app_volumes"] = av_map
                    _send_audio_cmd(f"APPMUTE {proc}")
                else:
                    m_bool = bool(m_val)
                    with STATE_LOCK:
                        av_map = dict(STATE.get("app_volumes") or {})
                        cur = dict(av_map.get(proc) or {"level": 100, "muted": False, "active": False})
                        cur["muted"] = m_bool
                        av_map[proc] = cur
                        STATE["app_volumes"] = av_map
                    _send_audio_cmd(f"APPMUTE {proc} " + ("1" if m_bool else "0"))
            with STATE_LOCK:
                out_av = dict((STATE.get("app_volumes") or {}).get(proc) or {"level": 100, "muted": False})
            out_av["proc"] = proc
            self._send_bytes(200, "application/json", json.dumps({"ok": True, "app_vol": out_av}).encode("utf-8"))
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
