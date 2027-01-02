# StartDeck Workspace Rules

## Keep StartDeck Running
- Do **not** stop a running StartDeck instance unless required (for example, `build_local.ps1` stops `StartDeck.exe` and helper executables so Windows does not lock `.exe` files during a rebuild).
- Whenever StartDeck is stopped for a rebuild or test, **always start `dist\StartDeck\StartDeck.exe` back up** (`BypassSandbox: true`, `IsDaemon: true`) before replying, and verify `http://127.0.0.1:8080/status` responds `200` so connected tablets and phones reconnect automatically without a manual relaunch.

## PlayBook Compatibility
- Keep all tablet-side JavaScript inside `deck.py` strictly **ES5** (`var`, `function`, no `let`/`const`, no arrow functions, no template literals) for the 2012 BlackBerry PlayBook browser.

## Release & Git Safety
- Never push to `prod` without explicit user approval.
- Never commit user-local files (`deck_config.json`, `deck_usage.json`, `deck_apps.json`, `icon_cache/`, `*.keystore`, `dist/`, `build/`).

## Versioning Scheme
- Always use the 4-part format `(big release).(new feature add).(bug fix)+(new apk/exe creation)` in `version.py` (for example, `0.0.2+10`):
  - **1st digit (`big release`)**: Major milestone or breaking release.
  - **2nd digit (`new feature add`)**: New user-facing feature added.
  - **3rd digit (`bug fix`)**: Bug fixes or polish without new features.
  - **4th digit (`+new apk/exe creation`)**: Build/creation number incremented whenever a new EXE/APK build is created (e.g., `+10`).
