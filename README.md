# StartDeck

Turn any BlackBerry PlayBook, Android tablet, iPad, or phone browser into a customizable **Stream Deck**, **live PC hardware monitor**, **media controller with 60 Hz WASAPI audio sine waves**, and **smart offline/online Clock**—powered by a lightweight Windows tray app with built-in GitHub auto-updates.

## Features

- **Visual PC Layout Editor** (`http://127.0.0.1:8080/editor`):
  - 1:1 scaled device preview with **PlayBook**, **10 popular tablets**, **10 popular phones**, **Custom sizes**, and **Landscape / Portrait** toggle.
  - Per-row Flutter-style **Expanded (flex)** sizing (`1`–`8`) right beside the preview.
  - Drag-and-drop tile reordering, custom tabs, most-used-first PC app picker, and native **Browse .exe...** file dialog.
  - Live hardware temps, media playback, and audio wave preview.
- **Embedded Hardware & Audio Helpers** (`libs/`):
  - `sensor_helper.exe` (LibreHardwareMonitorLib) — live CPU, GPU, VRAM temps, load, wattage, fan RPM, and RAM usage with zero external installs.
  - `audio_helper.exe` (WASAPI Loopback 32-band FFT) — 60 Hz audio-reactive background sine waves.
- **Channel-Aware Auto-Updater**:
  - `prerelease` builds check GitHub Pre-releases only (`staging`).
  - `release` builds check stable GitHub Releases only (`prod`).
  - Preserves your `deck_config.json`, `deck_usage.json`, and `icon_cache/` across updates.

## Quick Start

1. Install Python dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
2. Double-click `Start Deck Tray.bat` to launch silently to the Windows system tray.
3. Right-click the tray icon → **Open Layout Editor** on your PC, and open `http://<your-pc-ip>:8080` on your tablet.

## Branch & Release Workflow

- `dev` — Active development.
- `staging` — Testing builds; GitHub Actions publishes a weekly **Pre-release** every Sunday (or manually via workflow dispatch).
- `prod` — Stable builds; GitHub Actions publishes a **Release** monthly on the 1st (or manually for urgent bug fixes).
