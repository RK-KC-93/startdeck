import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
from tkinter.scrolledtext import ScrolledText
import webbrowser

import pystray
from PIL import Image, ImageDraw

import updater
from version import CHANNEL, VERSION

if "--server" in sys.argv:
    import deck
    deck.run_server()
    sys.exit(0)

if "--apply-update" in sys.argv:
    idx = sys.argv.index("--apply-update")
    if idx + 1 < len(sys.argv):
        updater.apply_update(sys.argv[idx + 1])
    sys.exit(0)


def _is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _try_elevate():
    if os.name != "nt" or "--no-elevate" in sys.argv or _is_admin():
        return
    try:
        if getattr(sys, "frozen", False):
            exe = sys.executable
            args = [a for a in sys.argv[1:] if a != "--no-elevate"]
        else:
            exe = sys.executable
            args = [os.path.abspath(__file__)] + [a for a in sys.argv[1:] if a != "--no-elevate"]
        params = subprocess.list2cmdline(args) if args else None
        workdir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, workdir, 1)
        if rc > 32:
            sys.exit(0)
    except Exception:
        pass


_try_elevate()

# Single-instance guard (prevents more than one tray icon running)
MUTEX_NAME = "Global\\PlayBookStreamDeckTray"
_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
ERROR_ALREADY_EXISTS = 183
if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
    sys.exit(0)

SCRIPT_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
DECK_SCRIPT = os.path.join(SCRIPT_DIR, "deck.py")

proc = None
logs = []
log_lock = threading.Lock()
log_win = None
log_text = None

def make_icon():
    img = Image.new("RGB", (64, 64), (15, 23, 42))
    d = ImageDraw.Draw(img)
    for r in (10, 26, 42):
        for c in (10, 26, 42):
            d.rounded_rectangle([c, r, c + 12, r + 12], radius=3, fill=(56, 189, 248))
    return img

def _win_alive():
    try:
        return bool(log_win and log_win.winfo_exists())
    except tk.TclError:
        return False

def append_log(line):
    stamp = time.strftime("%H:%M:%S")
    entry = f"[{stamp}] {line.rstrip()}\n"
    with log_lock:
        logs.append(entry)
        if len(logs) > 500:
            del logs[0]
    if log_text and _win_alive():
        try:
            log_win.after(0, _write_to_ui, entry)
        except tk.TclError:
            pass

def _write_to_ui(entry):
    if log_text and _win_alive():
        try:
            log_text.configure(state="normal")
            log_text.insert(tk.END, entry)
            log_text.see(tk.END)
            log_text.configure(state="disabled")
        except tk.TclError:
            pass

def start_server():
    global proc
    stop_server()
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--server"]
    else:
        exe_dir = os.path.dirname(sys.executable)
        exe_name = os.path.basename(sys.executable).replace("pythonw", "python")
        candidate = os.path.join(exe_dir, exe_name)
        py_exe = candidate if os.path.exists(candidate) else sys.executable
        cmd = [py_exe, DECK_SCRIPT]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        env=env,
    )
    append_log("Started deck.py")
    def reader(p):
        for line in p.stdout:
            append_log(line)
    threading.Thread(target=reader, args=(proc,), daemon=True).start()

def stop_server():
    global proc
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        append_log("Stopped deck.py")
    proc = None

def open_logs(icon=None, item=None):
    global log_win, log_text
    if _win_alive():
        try:
            log_win.lift()
            return
        except tk.TclError:
            log_win = None
            log_text = None

    def run_ui():
        global log_win, log_text
        log_win = tk.Tk()
        log_win.title("PlayBook Stream Deck - Logs")
        log_win.geometry("620x360")
        log_win.configure(bg="#0d0d10")

        def on_close():
            global log_win, log_text
            w = log_win
            log_win = None
            log_text = None
            if w:
                w.destroy()

        log_win.protocol("WM_DELETE_WINDOW", on_close)
        log_text = ScrolledText(
            log_win, bg="#0d0d10", fg="#e2e8f0",
            font=("Consolas", 10), state="disabled"
        )
        log_text.pack(fill="both", expand=True, padx=8, pady=8)
        with log_lock:
            existing = "".join(logs)
        log_text.configure(state="normal")
        log_text.insert(tk.END, existing)
        log_text.see(tk.END)
        log_text.configure(state="disabled")
        log_win.mainloop()

    threading.Thread(target=run_ui, daemon=True).start()

def open_editor(icon=None, item=None):
    webbrowser.open("http://127.0.0.1:8080/editor")

def _auto_update_enabled():
    cfg_path = os.path.join(SCRIPT_DIR, "deck_config.json")
    try:
        if os.path.exists(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                return bool(json.load(f).get("auto_update", True))
    except Exception:
        pass
    return True

_update_in_progress = False


def _prompt_update(res):
    def _ui():
        global _update_in_progress
        r = tk.Tk()
        r.withdraw()
        r.attributes("-topmost", True)
        ok = messagebox.askyesno(
            "StartDeck Update Available",
            f"A new {res['channel']} version v{res['latest']} is available (current: v{res['current']}).\n\nUpdate and restart StartDeck now?",
            parent=r,
        )
        r.destroy()
        if ok and res.get("download_url") and not _update_in_progress:
            _update_in_progress = True
            append_log(f"Applying update v{res['latest']}...")
            updater.spawn_apply_update(res["download_url"])
    threading.Thread(target=_ui, daemon=True).start()

def check_updates_menu(icon=None, item=None):
    def _worker():
        append_log(f"Checking {CHANNEL} updates (current v{VERSION})...")
        res = updater.check_for_update()
        if not res.get("ok"):
            append_log(f"Update check failed: {res.get('error')}")
            return
        if res.get("has_update"):
            append_log(f"Update available: v{res['latest']}")
            _prompt_update(res)
        else:
            append_log(f"Up to date: v{res['current']} ({res['channel']})")
            def _info():
                r = tk.Tk()
                r.withdraw()
                r.attributes("-topmost", True)
                messagebox.showinfo("StartDeck", f"You are up to date (v{res['current']} • {res['channel']}).", parent=r)
                r.destroy()
            threading.Thread(target=_info, daemon=True).start()
    threading.Thread(target=_worker, daemon=True).start()

def _startup_auto_update():
    global _update_in_progress
    time.sleep(15)
    if _update_in_progress or not _auto_update_enabled():
        return
    res = updater.check_for_update()
    if not _update_in_progress and res.get("ok") and res.get("has_update") and res.get("download_url"):
        _update_in_progress = True
        append_log(f"Auto-updating to v{res['latest']} ({res['channel']})...")
        updater.spawn_apply_update(res["download_url"])

def restart(icon, item):
    append_log("Restarting...")
    start_server()

def quit_app(icon, item):
    stop_server()
    icon.stop()

if __name__ == "__main__":
    append_log("Running as Administrator" if _is_admin() else "Running without Administrator (CPU temp may be unavailable)")
    start_server()
    threading.Thread(target=_startup_auto_update, daemon=True).start()
    menu = pystray.Menu(
        pystray.MenuItem("Open Layout Editor", open_editor),
        pystray.MenuItem("Show Logs", open_logs, default=True),
        pystray.MenuItem("Check for Updates", check_updates_menu),
        pystray.MenuItem("Restart (Reload Code)", restart),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Exit", quit_app),
    )
    tray = pystray.Icon("playbook_deck", make_icon(), "PlayBook Stream Deck", menu)
    tray.run()