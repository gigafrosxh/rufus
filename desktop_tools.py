"""Local Windows operations offered to the Rufus conversation as typed tools."""
import ctypes
import os
import re
import shutil
import stat
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit


USER = Path.home()
SYSTEM = Path(os.environ["SystemRoot"]) / "System32"
TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".log", ".json", ".toml", ".yaml", ".yml", ".xml", ".ini"}
DOCUMENT_EXTENSIONS = TEXT_EXTENSIONS | {
    ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".rtf", ".png", ".jpg",
    ".jpeg", ".gif", ".webp", ".bmp", ".mp3", ".wav", ".mp4", ".mkv", ".webm",
}
PRIVATE_PARTS = {".codex", ".ssh", ".gnupg", ".aws", ".azure", ".kube", "credentials", "secrets"}
APP_ALIASES = {
    "editor": SYSTEM / "notepad.exe",
    "rechner": SYSTEM / "calc.exe",
    "datei-explorer": Path(os.environ["SystemRoot"]) / "explorer.exe",
    "paint": SYSTEM / "mspaint.exe",
}
SETTINGS = {
    "sound": "ms-settings:sound", "anzeige": "ms-settings:display",
    "bluetooth": "ms-settings:bluetooth", "netzwerk": "ms-settings:network",
    "speicher": "ms-settings:storagesense", "apps": "ms-settings:appsfeatures",
    "benachrichtigungen": "ms-settings:notifications",
}


def checked_path(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise ValueError("Gib einen lokalen Dateipfad an.")
    if re.fullmatch(r"[a-zA-Z]:", value.strip()):
        value = value.strip() + "\\"
    path = Path(value).expanduser()
    if not path.is_absolute() and not path.drive:
        path = USER / path
    if not path.is_absolute() or not re.fullmatch(r"[a-zA-Z]:", path.drive):
        raise ValueError("Dieses Werkzeug erwartet einen Pfad auf einem lokalen Laufwerk.")
    return path.resolve()


def public_text_path(path):
    if any(part.casefold() in PRIVATE_PARTS or part.casefold().startswith(".env") for part in path.parts):
        raise ValueError("Dieser Pfad kann Zugangsdaten enthalten.")
    if any(term in path.stem.casefold() for term in ("password", "passwort", "credential", "secret", "token", "private_key")):
        raise ValueError("Diese Datei kann Zugangsdaten enthalten.")


def summary(path):
    info = path.stat()
    return {"name": path.name, "pfad": str(path), "ordner": path.is_dir(),
            "bytes": info.st_size, "geaendert": datetime.fromtimestamp(info.st_mtime).isoformat(timespec="seconds")}


def file_operation(args):
    operation = args.get("operation")
    path = checked_path(args.get("pfad"))
    if operation == "info":
        return summary(path)
    if operation == "ordner_anzeigen":
        entries = []
        with os.scandir(path) as items:
            for entry in items:
                entries.append({"name": entry.name, "ordner": entry.is_dir(follow_symlinks=False)})
                if len(entries) == 81:
                    break
        return {"pfad": str(path), "eintraege": entries[:80], "gekuerzt": len(entries) > 80}
    if operation == "suchen":
        if not path.is_dir():
            raise ValueError("Der Suchordner wurde nicht gefunden.")
        query = args.get("text", "").strip().casefold()
        if not query:
            raise ValueError("Gib einen Teil des Dateinamens an.")
        hits = []
        deadline = time.monotonic() + 2.5
        for root, directories, files in os.walk(path, followlinks=False):
            if time.monotonic() > deadline or len(hits) >= 30:
                break
            directories[:] = [name for name in directories if name.casefold() not in PRIVATE_PARTS
                              and not is_reparse_point(Path(root, name))]
            for name in (*directories, *files):
                if query in name.casefold():
                    hits.append(str(Path(root, name)))
                    if len(hits) == 30:
                        break
        return {"treffer": hits, "gekuerzt": len(hits) == 30 or time.monotonic() > deadline}
    if operation == "oeffnen":
        if not path.exists():
            raise ValueError("Der Pfad existiert nicht.")
        if path.is_file() and path.suffix.casefold() not in DOCUMENT_EXTENSIONS:
            raise ValueError("Datei öffnen unterstützt Dokumente und Medien. Installierte Programme öffnest du über die App-Liste.")
        os.startfile(path)
        return {"geoeffnet": str(path)}
    if operation == "ordner_anlegen":
        path.mkdir()
        return {"erstellt": str(path)}
    if operation == "text_lesen":
        public_text_path(path)
        if path.suffix.casefold() not in TEXT_EXTENSIONS:
            raise ValueError("Dieses Werkzeug liest nur unterstützte Textdateien.")
        with path.open("rb") as source:
            data = source.read(8001)
        return {"text": data[:8000].decode("utf-8-sig", errors="replace"), "gekuerzt": len(data) > 8000}
    if operation == "text_anlegen":
        public_text_path(path)
        text = args.get("text")
        if path.suffix.casefold() not in {".txt", ".md", ".csv"} or not isinstance(text, str) or len(text) > 10000:
            raise ValueError("Gib Text mit bis zu 10.000 Zeichen für eine neue TXT-, MD- oder CSV-Datei an.")
        with path.open("x", encoding="utf-8") as destination:
            destination.write(text)
        return {"erstellt": str(path)}
    if operation == "verschieben":
        destination = checked_path(args.get("ziel"))
        public_text_path(path)
        public_text_path(destination)
        path.rename(destination)
        return {"verschoben": str(destination)}
    if operation == "kopieren":
        destination = checked_path(args.get("ziel"))
        public_text_path(path)
        public_text_path(destination)
        with path.open("rb") as source, destination.open("xb") as target:
            try:
                shutil.copyfileobj(source, target)
            except OSError:
                target.close()
                destination.unlink()
                raise
        return {"kopiert": str(destination)}
    raise ValueError("Unbekannte Dateiaktion.")


def is_reparse_point(path):
    try:
        return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return True


def write_clipboard(value):
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    window = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None,
                                    kernel32.GetModuleHandleW(None), None)
    if not window:
        raise OSError("clipboard owner")
    try:
        if not user32.OpenClipboard(window):
            raise ValueError("Die Zwischenablage ist gerade belegt.")
        try:
            data = (value + "\0").encode("utf-16-le")
            memory = kernel32.GlobalAlloc(2, len(data))
            if not memory:
                raise OSError("clipboard allocation")
            try:
                address = kernel32.GlobalLock(memory)
                if not address:
                    raise OSError("clipboard lock")
                ctypes.memmove(address, data, len(data))
                kernel32.GlobalUnlock(memory)
                if not user32.EmptyClipboard() or not user32.SetClipboardData(13, memory):
                    raise OSError("clipboard write")
                memory = None
            finally:
                if memory:
                    kernel32.GlobalFree(memory)
        finally:
            user32.CloseClipboard()
    finally:
        user32.DestroyWindow(window)


class DesktopTools:
    def __init__(self):
        self.apps = {}
        self.windows = {}
        self.ru_pid = int(os.environ.get("RUFUS_DESKTOP_PID", "0"))
        self.user32 = ctypes.windll.user32
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.user32.IsIconic.argtypes = [wintypes.HWND]
        self.user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user32.IsWindowVisible.argtypes = [wintypes.HWND]

    def window_info(self, window):
        process = wintypes.DWORD()
        self.user32.GetWindowThreadProcessId(window, ctypes.byref(process))
        title = ctypes.create_unicode_buffer(256)
        self.user32.GetWindowTextW(window, title, len(title))
        return process.value, title.value

    def list_windows(self):
        found = []
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        @enum_proc
        def add(window, _):
            if self.user32.IsWindowVisible(window):
                pid, title = self.window_info(window)
                if title and pid != self.ru_pid:
                    found.append((window, pid, title))
            return len(found) < 40

        self.user32.EnumWindows(add, 0)
        self.windows = {str(index): row[:2] for index, row in enumerate(found, 1)}
        active = self.user32.GetForegroundWindow()
        return {"fenster": [{"id": str(index), "titel": title, "aktiv": handle == active}
                            for index, (handle, _, title) in enumerate(found, 1)]}

    def window_target(self, item_id):
        target = self.windows.get(item_id)
        if target is not None and self.window_info(target[0])[0] == target[1]:
            return target
        return None

    def list_apps(self, query):
        locations = [
            Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ["PROGRAMDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        apps = dict(APP_ALIASES)
        for directory in locations:
            for entry in directory.rglob("*.lnk"):
                name = entry.stem
                if not any(term in name.casefold() for term in ("uninstall", "deinstall", "remove ")):
                    apps.setdefault(name, entry)
        query = query.casefold()
        matched = sorted(((name, path) for name, path in apps.items() if query in name.casefold()),
                         key=lambda item: (item[0].casefold() != query, item[0].casefold()))[:35]
        self.apps = {str(index): path for index, (_, path) in enumerate(matched, 1)}
        return {"apps": [{"id": str(index), "name": name} for index, (name, _) in enumerate(matched, 1)]}

    def apps_operation(self, args):
        operation = args.get("operation")
        item_id = args.get("id")
        if operation == "apps_suchen":
            return self.list_apps(args.get("text") or "")
        if operation == "app_oeffnen":
            path = self.apps.get(item_id)
            if path is None:
                raise ValueError("Suche die App zuerst und verwende die gefundene ID.")
            os.startfile(path)
            return {"gestartet": path.stem}
        if operation == "fenster_anzeigen":
            return self.list_windows()
        if operation == "fenster_wechseln":
            target = self.window_target(item_id)
            if target is None:
                raise ValueError("Lies die Fensterliste erneut und wähle ein vorhandenes Fenster.")
            handle, owner = target
            if self.user32.IsIconic(handle):
                self.user32.ShowWindowAsync(handle, 9)
            self.user32.SetForegroundWindow(handle)
            for _ in range(10):
                if self.user32.GetForegroundWindow() == handle:
                    return {"aktiv": True}
                time.sleep(0.07)
            raise ValueError("Windows hat den Vordergrundwechsel nicht bestätigt. WinApp UI kann das Fenster über seine Fenster-ID direkt ansprechen.")
        raise ValueError("Unbekannte App- oder Fensteraktion.")

    def utility_operation(self, args):
        operation = args.get("operation")
        value = args.get("text") or ""
        if operation == "webseite_oeffnen":
            if not isinstance(value, str) or any(ord(char) < 32 for char in value):
                raise ValueError("Gib eine gültige Webadresse an.")
            url = urlsplit(value)
            if url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password:
                raise ValueError("Gib eine HTTP- oder HTTPS-Adresse ohne Zugangsdaten an.")
            os.startfile(value)
            return {"geoeffnet": url.hostname}
        if operation == "einstellungen_oeffnen":
            page = SETTINGS.get(value)
            if page is None:
                raise ValueError("Wähle sound, anzeige, bluetooth, netzwerk, speicher, apps oder benachrichtigungen.")
            os.startfile(page)
            return {"geoeffnet": value}
        if operation == "uhrzeit":
            return {"ortszeit": datetime.now().astimezone().isoformat(timespec="seconds")}
        if operation == "speicherplatz":
            path = checked_path(value or str(USER))
            total, used, free = shutil.disk_usage(path)
            return {"gesamt_bytes": total, "belegt_bytes": used, "frei_bytes": free}
        if operation == "zwischenablage_schreiben":
            if not isinstance(value, str) or not 1 <= len(value) <= 4000:
                raise ValueError("Gib bis zu 4.000 Zeichen für die Zwischenablage an.")
            write_clipboard(value)
            return {"kopiert": True}
        raise ValueError("Unbekannte Windows-Hilfsfunktion.")

    def run(self, tool, args):
        try:
            if tool == "windows_apps":
                return self.apps_operation(args)
            if tool == "windows_dateien":
                return file_operation(args)
            if tool == "windows_hilfen":
                return self.utility_operation(args)
            return {"fehler": "Unbekanntes Werkzeug."}
        except (ValueError, TypeError) as error:
            return {"fehler": str(error)}
        except FileNotFoundError:
            return {"fehler": "Die Datei, der Ordner oder die App wurde nicht gefunden."}
        except FileExistsError:
            return {"fehler": "Das Ziel existiert bereits."}
        except PermissionError:
            return {"fehler": "Das Windows-Konto hat dort keinen Zugriff oder die Datei wird gerade verwendet."}
        except OSError:
            return {"fehler": "Windows konnte die Aktion nicht abschließen."}
