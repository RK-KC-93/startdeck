# StartDeck Workspace Rules

## Keep StartDeck Running
- Do **not** stop a running StartDeck instance unless required (for example, `build_local.ps1` stops `StartDeck.exe` and helper executables so Windows does not lock `.exe` files during a rebuild).
- Whenever StartDeck is stopped for a rebuild or test, **always start `dist\StartDeck\StartDeck.exe` back up** (`BypassSandbox: true`, `IsDaemon: true`) before replying, and verify `http://127.0.0.1:8080/status` responds `200` so connected tablets and phones reconnect automatically without a manual relaunch.

## PlayBook Compatibility
- Keep all tablet-side JavaScript inside `deck.py` strictly **ES5** (`var`, `function`, no `let`/`const`, no arrow functions, no template literals) for the 2012 BlackBerry PlayBook browser.

## Release & Git Safety
- Never push to `prod` without explicit user approval.
- Never commit user-local files (`deck_config.json`, `deck_usage.json`, `deck_apps.json`, `icon_cache/`, `*.keystore`, `dist/`, `build/`).
