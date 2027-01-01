# StartDeck

Turn any BlackBerry PlayBook, Android tablet, Android phone, iPad, or desktop browser into a customizable **Stream Deck**, **live PC hardware monitor**, **multi-app media controller with 60 Hz WASAPI audio sine waves**, **per-app & master volume mixer**, and **smart offline/online Clock**—powered by a standalone Windows tray app with a native Kotlin Android companion app and built-in GitHub auto-updates.

See [ARCHITECTURE.md](ARCHITECTURE.md) for a detailed breakdown of the system design, endpoints, and build pipelines.

## Features

- **Built-in Non-Deletable Tabs + Custom Tabs**:
  - **Clock**: Digital & Analog styles, live weather & hardware temps, full-width top **Power Off PC** (2-tap confirmation) and **Power On PC** (Wake-on-LAN in the Android app when offline), plus automatic offline fallback when the PC disconnects.
  - **Home**: Customizable Stream Deck grid with Top Temps, Now Playing, and Master Volume rows.
  - **Media**: Vertically scrollable multi-player view showing **all active PC media apps simultaneously** (e.g., Chrome, Metrolist, Spotify), each with independent album art, seeker slider, playback buttons, and per-app volume.
  - **Custom Tabs**: Add, rename, reorder, and delete custom app/hotkey/system/Pomodoro/scene tabs.
- **Multi-App Now Playing & Per-App Volume**:
  - **Priority Sliding Switcher**: Automatically orders active players so apps currently playing sound appear first, followed by open audio-ready apps (up to 3 inline + a `+N` dropdown when more than 3 are active).
  - **Expanded `1:1:2:1:1` Controls**: `Prev` | `-5s` | `Play/Pause` | `+5s` | `Next` targeting the selected app directly via Windows GSMTC.
  - **Interactive Seeker Slider**: Touch/mouse scrubbing bar with live `M:SS` elapsed/total timestamps.
  - **Compact Per-App Volume Slider**: 20-bar ascending signal-tower slider + mute button right below the media buttons controlling that specific app's Windows mixer volume.
- **Master Volume Row**:
  - Full-height 24-bar ascending **signal-tower volume slider** + left Mute button controlling Windows Master Volume (`IAudioEndpointVolume`).
- **Visual PC Layout Editor** (`http://127.0.0.1:8080/editor`):
  - 1:1 scaled device preview (**PlayBook**, **10 popular tablets**, **10 popular phones**, **Custom sizes**, and **Landscape / Portrait** toggle).
  - Per-row Flutter-style **Expanded (flex)** sizing (`1`–`8`) right beside the preview, with `+ Add Tile` in the top-right bar.
  - Drag-and-drop tile reordering, most-used-first PC app picker, native **Browse .exe...** dialog, and live temps/media/volume/wave preview.
  - Local Wi-Fi (RFC1918 LAN) access toggle and explicit IP allowlist.
- **Native Kotlin Android Companion App** (`libs/StartDeck.apk`):
  - Fullscreen immersive WebView with native `FLAG_KEEP_SCREEN_ON`, UDP LAN auto-discovery (port `8081`), Wake-on-LAN magic packet (`Power On PC` when offline), and automatic in-app APK self-updating synced to the PC version.
- **Embedded Hardware & Audio Helpers** (`libs/`):
  - `sensor_helper.exe` (`LibreHardwareMonitorLib` + motherboard fallback) — live CPU, GPU, VRAM temps, load, wattage, fan RPM, and RAM usage. `StartDeck.exe` automatically prompts for Administrator (UAC) on normal launch so CPU temps work out of the box (falling back gracefully if declined).
  - `audio_helper.exe` (WASAPI Loopback 32-band FFT + Core Audio volume/session mixer) — 60 Hz audio-reactive background sine waves, master volume, and per-app session volume.
- **Channel-Aware Auto-Updater**:
  - `prerelease` builds check GitHub Pre-releases only (`staging`).
  - `release` builds check stable GitHub Releases only (`prod`).
  - Preserves `deck_config.json`, `deck_usage.json`, `deck_apps.json`, and `icon_cache/` across updates.

## Quick Start (Windows App)

1. Download **`StartDeck-v*-win64.zip`** from [Releases](https://github.com/RK-KC-93/startdeck/releases) and extract it.
2. Double-click **`StartDeck.exe`** (accept the UAC prompt for CPU temp sensors) to launch to your Windows system tray.
3. Right-click the tray icon → **Open Layout Editor** on your PC, and open `http://<your-pc-ip>:8080` on your tablet or phone (or tap **Download Android App** on the **Clock** tab).

### Run from Source (Developers)

1. Install Python dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
2. Double-click `Start Deck Tray.bat` (or run `pythonw deck_tray.py`).
3. To build everything locally (`audio_helper.exe`, `sensor_helper.exe`, `StartDeck.apk`, and `dist\StartDeck\StartDeck.exe`):
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\build_local.ps1
   ```

## Branch & Release Workflow

- `dev` — Active development.
- `staging` — Testing builds; GitHub Actions publishes a **Pre-release** on push / weekly Sunday schedule.
- `prod` — Stable builds; GitHub Actions publishes a **Release** on push / monthly 1st schedule.
