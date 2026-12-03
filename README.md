# Rufus

Rufus ist ein deutschsprachiger Sprachassistent für Windows und macOS. Nach
„Rufus“ öffnet er ein Gespräch mit Gemini Live. Er kann native Apps und Fenster
bedienen und Arbeitsaufträge an die installierte Codex CLI weitergeben.

## Installieren

Lade das passende Paket unter [GitHub Releases](https://github.com/gigafrosxh/rufus/releases)
herunter. Benötigt werden Python 3.10 oder neuer, ein eigener Gemini-API-Schlüssel
und für Codex-Aufträge eine installierte, angemeldete Codex CLI.

### Windows x64

1. ZIP an einem dauerhaften Ort entpacken und PowerShell dort öffnen.
2. Live-Abhängigkeiten installieren.

   ```powershell
   python -m pip install -r requirements-live.txt
   powershell -NoProfile -File .\Install-WinAppUi.ps1
   powershell -NoProfile -File .\Install-Rufus.ps1
   ```

3. Im Infobereich **Rufus → Gemini Live einrichten** öffnen. Den API-Schlüssel
   in das verdeckte Feld einfügen. Windows speichert ihn benutzergebunden
   verschlüsselt.
4. Über **Einstellungen** Mikrofon, Aufweckpegel, Sprachausgabe und Autostart
   festlegen. **Live-Gespräch starten** funktioniert auch ohne Aktivierungswort.

### macOS 13 oder neuer

Wähle `arm64` für Apple Silicon oder `x64` für Intel. Entpacke das ZIP und
führe im entpackten Ordner `bash Install-Mac.sh` aus. Das Skript legt die
Python-Umgebung unter `~/Library/Application Support/Rufus` an. Das Release
ist ad-hoc signiert und enthält keine Apple-Notarisierung.

Im Menüleistensymbol **Rufus** kannst du den Gemini-Schlüssel im
macOS-Schlüsselbund hinterlegen, Live starten und den Anmeldestart umschalten.
Erlaube Mikrofon und Spracherkennung für das Aktivierungswort. Rufus verwendet
auf macOS das Standardmikrofon und setzt verfügbare deutsche Offline-Erkennung
voraus. Der manuelle Live-Start bleibt verfügbar, wenn nur die Offline-Erkennung
fehlt. Bedienungshilfen und Bildschirmaufnahme werden für die jeweiligen
Werkzeuge benötigt. macOS kann für Python-basierte Werkzeuge den ausführenden
Prozess separat in den Datenschutzeinstellungen anzeigen.

## Was Rufus kann

| Funktion | Windows | macOS |
|---|---|---|
| Gemini Live, lokale Aktivierung, Codex CLI | Ja | Ja |
| Apps öffnen, Dateien suchen und verwalten | Ja | Ja |
| Bedienung der Oberfläche | WinApp UI | macOS Accessibility |
| Tastatur | App-Shortcuts, ausgewählte Windows-Kürzel, Texteingabe | App-Shortcuts und Texteingabe |
| Bildschirm | Aktives Fenster oder alle Monitore, einmalig oder laufend | Einzelbilder des Hauptmonitors |
| Mausaktionen | Klick, Doppelklick, Rechtsklick und Bildpunktklick | Elemente per Accessibility auslösen |
| Start bei Anmeldung | Windows-Autostart | Optional über die Menüleiste |

Probier „Öffne die Soundeinstellungen“, „Drück Strg+S“ oder „Schau dir das
aktive Fenster an“. Auf Windows startet „Bildschirmfreigabe starten“ die
laufende Ansicht und zeigt **Rufus · Bildschirm** an. „Bildschirmfreigabe
beenden“ stoppt sie. Beende ein Gespräch über das Rufus-Menü oder den Stoppknopf.
Ein Gespräch endet automatisch nach zehn Minuten.

Das Aktivierungswort läuft lokal. Während eines Live-Gesprächs sendet Rufus
Mikrofonton an Google. Bildschirmbilder werden auf Anforderung an Gemini
übermittelt. Rufus speichert keine dauerhaften Bildschirmaufnahmen. Codex
läuft im Workspace-Sandboxmodus mit GPT-5.6 Luna und Fast. App-Aktionen
laufen mit den Rechten des angemeldeten Benutzers.

## Entwickeln und veröffentlichen

Windows bauen: `powershell -NoProfile -File .\Install-Rufus.ps1 -NoAutostart -NoLaunch`.
macOS bauen: `bash macos/build.sh dist "$(cat VERSION)"`.
Die GitHub-Action baut Windows x64 und beide macOS-Architekturen. Für eine
Veröffentlichung `VERSION` und `CHANGELOG.md` aktualisieren und einen
gleichlautenden Tag wie `v0.1.0` pushen. Die Action veröffentlicht nach
erfolgreichen Builds ZIPs mit SHA-256-Prüfsummen.
