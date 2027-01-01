# StartDeck Architecture

StartDeck is a self-contained Windows Stream Deck server, hardware/audio telemetry bridge, and multi-device web + native Android client.

## System Overview

```
+-------------------------------------------------------------------+
| Windows PC                                                        |
|                                                                   |
|  StartDeck.exe (deck_tray.py)                                     |
|   ├── Auto-UAC self-elevation (ShellExecuteW "runas", optional)   |
|   ├── System tray UI, logs viewer, GitHub auto-updater            |
|   └── Spawns server (--server -> deck.py)                         |
|        ├── HTTP Server (0.0.0.0:8080, ThreadingHTTPServer)        |
|        ├── UDP Discovery Beacon (0.0.0.0:8081)                    |
|        ├── Windows GSMTC Poller (winsdk / winrt)                  |
|        ├── libs/sensor_helper.exe (stdin/stdout JSON)             |
|        └── libs/audio_helper.exe  (stdin/stdout FFT + Volume)     |
+---------------------------------+---------------------------------+
                                  | HTTP :8080 / UDP :8081
          +-----------------------+-----------------------+
          v                                               v
+-----------------------------+         +-----------------------------+
| Browser / 2012 PlayBook UI  |         | Android Companion App (APK) |
| (Strictly ES5 JS in deck.py)|         | (Kotlin WebView + Native)   |
| - Clock / Home / Media tabs |         | - UDP auto-discovery :8081  |
| - 60Hz Sine Wave Canvas     |         | - Wake-on-LAN (UDP :7/:9)   |
| - Touch Sliders & Grid      |         | - FLAG_KEEP_SCREEN_ON       |
+-----------------------------+         | - In-app APK self-updater   |
                                        +-----------------------------+
```

## Core Components

### 1. Tray Launcher & Auto-Updater (`deck_tray.py`, `updater.py`, `version.py`)
- **`deck_tray.py`**: Single-instance tray host (`Global\PlayBookStreamDeckTray`). On normal startup it calls `_try_elevate()` (`ShellExecuteW(..., "runas", ...)`), allowing `sensor_helper.exe` to load `WinRing0` for CPU temperature/power readings while falling back gracefully if UAC is declined (`--no-elevate`, `--server`, and `--apply-update` bypass elevation).
- **`updater.py`**: Queries GitHub Releases for `RK-KC-93/startdeck`, strictly filtering by `CHANNEL` (`"prerelease"` vs `"release"`). Downloads the release zip and replaces binaries while preserving `deck_config.json`, `deck_usage.json`, `deck_apps.json`, and `icon_cache/`.
- **`version.py`**: Single source of truth for `VERSION`, `CHANNEL`, and `apk_version_code()` (e.g. `0.0.1+5` → `105`).

### 2. HTTP Server, Media & Deck Engine (`deck.py`)
- **Access Control**:
  - Editor & PC-mutating endpoints (`/editor`, `/api/config`, `/api/reset_config`, `/api/browse_exe`, `/installed_apps`, `/api/update/*`) are strictly **localhost-only** (`127.0.0.1` / `::1`).
  - Deck/tablet endpoints (`/`, `/status`, `/layout`, `/audio`, `/thumb`, `/app_icon/*`, `/download/startdeck.apk`, `/tile/*`, `/cmd/*`, `/api/volume`, `/api/app_volume`, `/api/seek`, `/api/media_cmd`, `/api/media_session`) allow configured IPs and RFC1918 private LAN subnets when `allow_lan` is enabled.
- **Multi-Session Media Controller (GSMTC)**:
  - Enumerates all active `GlobalSystemMediaTransportControlsSession` instances via `winsdk`/`winrt`.
  - `_get_sorted_sessions()` prioritizes sessions actively playing audio/media first, followed by open audio sessions, then idle media sessions.
  - Captures per-session metadata (`title`, `artist`, `playing`, `pos`, `dur`, `app_vol`), per-session album art (`/thumb?sid=...`), and executes targeted `try_toggle_play_pause_async`, `try_skip_previous_async`, `try_skip_next_async`, and `try_change_playback_position_async` calls.
- **PlayBook ES5 Compatibility**:
  - All client-side JavaScript embedded in `deck.py`'s `HTML` template is strictly **ES5** (`var`, `function`, `XMLHttpRequest`, no `let`/`const`, no arrow functions, no template literals) so it runs on the 2012 BlackBerry PlayBook browser as well as modern phones/tablets.

### 3. PC Layout Editor (`editor_ui.py`)
- Served at `http://127.0.0.1:8080/editor`.
- Provides a 1:1 scaled device preview (PlayBook, 10 tablets, 10 phones, custom dimensions, Landscape/Portrait), per-row flex controls, non-deletable `Clock` / `Home` / `Media` tabs, custom tabs, drag-and-drop tile editing, most-used-first PC app ranking (`UserAssist` + taskbar pins + running processes + Deck usage), and native `.exe`/`.lnk` file picker.

### 4. Embedded C# Helpers (`libs/`)
- **`sensor_helper.cs` → `libs/sensor_helper.exe`**:
  - Uses `LibreHardwareMonitorLib.dll` with CPU, GPU, Memory, and Motherboard sensors enabled.
  - Emits JSON every 1.5s to stdout (`cpu`, `gpu`, `vram`, `ram`), falling back to motherboard/sub-hardware CPU temperature sensors if direct CPU registers are unavailable.
- **`audio_helper.cs` → `libs/audio_helper.exe`**:
  - **WASAPI Loopback FFT**: Captures default render audio every 16ms and outputs 32-band perceptual FFT arrays (`[b0,...,b31]`) for the 3-layer glowing sine wave canvas.
  - **Master Volume**: Uses `IAudioEndpointVolume` (`[PreserveSig]`) to emit `V <level> <muted>` and handle `VOL <0-100>` / `MUTE`.
  - **Per-App Mixer**: Uses `IAudioSessionManager2`, `IAudioSessionEnumerator`, `IAudioSessionControl2`, and `ISimpleAudioVolume` (`[PreserveSig]`) to emit `A [{"p":proc,"v":level,"m":muted,"a":active},...]` and handle `APPVOL <proc> <0-100>` / `APPMUTE <proc>`.

### 5. Native Android Companion App (`android/`)
- Built with pure Android SDK tools (`kotlinc`, `aapt2`, `d8`, `zipalign`, `apksigner`) via `android/build_apk.ps1`—no Gradle or AndroidX dependency.
- **`MainActivity.kt`**:
  - Fullscreen immersive `WebView` with `FLAG_KEEP_SCREEN_ON` controlled by JS bridge (`StartDeckNative`).
  - Listens on UDP `8081` (`STARTDECK_DISCOVER`) to auto-discover the PC's IP and MAC address.
  - Built-in offline Clock + **Power On PC** button sending UDP Wake-on-LAN magic packets (ports `9` and `7`) when the PC is offline.
  - Checks `pc_info.apk_version_code` from `/layout` and triggers automatic APK download + install via `ApkFileProvider` (`content://com.startdeck.app.apkprovider/update.apk`).

## CI/CD & Release Pipeline (`.github/workflows/`)
- **`staging-prerelease.yml`**: Triggered on push to `staging`, weekly Sunday cron, or manual dispatch. Compiles C# helpers, builds & signs `StartDeck.apk` using `STAGING_APK_KEYSTORE_*` secrets, packages `StartDeck-v<version>-win64.zip` via PyInstaller, and publishes a GitHub Pre-release.
- **`prod-release.yml`**: Same pipeline for `prod` (`CHANNEL = "release"`), publishing a stable GitHub Release.
