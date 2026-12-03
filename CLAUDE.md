# CLAUDE.md

Follow [AGENTS.md](AGENTS.md) for the architecture, trust boundaries, testing
and release process. The user-facing setup and platform parity are documented
in [README.md](README.md).

Start with the platform entry point for UI or microphone changes. Keep
Gemini function names and JSON-line messages compatible with both clients.
Test Windows actions against a disposable window and use the macOS matrix
for native compiler verification. Local credentials live in DPAPI or
Keychain and must not enter the repository.
