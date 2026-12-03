# AGENTS.md

Rufus is a local voice assistant for Windows and macOS. Keep platform-specific
desktop and audio code separate from the shared Gemini Live protocol.

## Code map

- `Rufus.cs`, `Microphone.cs`, `GeminiSession.cs`, `WindowActions.cs`: WinForms app, microphone, encrypted key storage, native window actions.
- `gemini_live.py`: shared Gemini audio and tool protocol. Messages are UTF-8 JSON lines between the app and Python.
- `desktop_tools.py`, `winapp_ui.py`, `screen_view.py`: Windows actions, UI Automation and on-demand or live screen frames.
- `macos/main.swift`: menu bar app, local Speech wake word, audio, Keychain and Codex process.
- `macos_tools.py`: macOS Accessibility, workspace and capture tools.
- `.github/workflows/release.yml`: platform builds and semver-tag releases.

## Working rules

- Preserve local wake-word recognition. Open Gemini only when the user starts a session.
- Do not persist API keys in files or logs. Windows uses DPAPI and macOS uses the Keychain. Keep raw audio and screenshots out of logs.
- Keep desktop tools typed and app-scoped. Verify a selected window or element immediately before an operation and distinguish a successful invocation from a verified outcome.
- A continuous screen share requires a user request, a visible status and a stop path.
- Keep platform differences explicit. Successful syntax checks on a different OS do not replace native builds or runtime tests.
- Run the corresponding build command from README and Python syntax checks before a release. For manual testing use a disposable app or fixture.
- Update `VERSION` and `CHANGELOG.md` together for a SemVer release. Push a matching `vX.Y.Z` tag only when a release is requested.

Never add machine-specific binaries, credentials, personal transcripts or captured screenshots to Git.
