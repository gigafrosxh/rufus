"""Native macOS implementations for the shared Rufus protocol."""
import asyncio
import io
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
import re

from AppKit import NSWorkspace, NSPasteboard, NSPasteboardTypeString
from ApplicationServices import (
    AXIsProcessTrusted, AXUIElementCreateApplication, AXUIElementCopyAttributeValue,
    AXUIElementPerformAction, AXUIElementSetAttributeValue,
)
from PIL import Image
import Quartz


def launch(*args):
    subprocess.run(["/usr/bin/open", *args], check=True, timeout=8, capture_output=True)


def open_path(path):
    if not path.exists():
        raise ValueError("Der Pfad existiert nicht.")
    launch(str(path))


class MacDesktop:
    def __init__(self):
        self.ru_pid = int(os.environ.get("RUFUS_DESKTOP_PID", "0"))
        self.apps = {}
        self.windows = {}

    def window_target(self, item_id):
        return self.windows.get(item_id)

    def run(self, tool, args):
        try:
            if tool == "windows_apps":
                return self.apps_operation(args)
            if tool == "windows_dateien":
                return self.files_operation(args)
            if tool == "windows_hilfen":
                return self.utility(args)
            raise ValueError("Unbekanntes Werkzeug.")
        except (ValueError, KeyError) as error:
            return {"fehler": str(error)}
        except (OSError, subprocess.SubprocessError):
            return {"fehler": "macOS konnte die Aktion nicht abschließen."}

    def apps_operation(self, args):
        workspace = NSWorkspace.sharedWorkspace()
        action = args["operation"]
        if action == "apps_suchen":
            query = args.get("text", "").casefold()
            roots = (Path("/Applications"), Path("/System/Applications"),
                     Path("/System/Applications/Utilities"), Path.home() / "Applications")
            found = sorted({p for root in roots for p in root.glob("*.app") if query in p.stem.casefold()})[:35]
            self.apps = {str(i): p for i, p in enumerate(found, 1)}
            return {"apps": [{"id": i, "name": p.stem} for i, p in self.apps.items()]}
        if action == "app_oeffnen":
            app = self.apps.get(args.get("id"))
            if app is None:
                raise ValueError("Suche die App zuerst.")
            launch("-a", str(app))
            return {"gestartet": app.stem}
        if action == "fenster_anzeigen":
            active = workspace.frontmostApplication()
            apps = [app for app in workspace.runningApplications()
                    if app.activationPolicy() == 0 and app.processIdentifier() != self.ru_pid]
            self.windows = {str(i): app for i, app in enumerate(apps, 1)}
            return {"fenster": [{"id": i, "titel": app.localizedName(),
                                 "aktiv": bool(active and app.processIdentifier() == active.processIdentifier())}
                                 for i, app in self.windows.items()]}
        if action == "fenster_wechseln":
            app = self.window_target(args.get("id"))
            if app is None or app.isTerminated() or not app.activateWithOptions_(2):
                raise ValueError("macOS hat den App-Wechsel nicht bestätigt.")
            return {"aktiviert": app.localizedName()}
        raise ValueError("Unbekannte App-Aktion.")

    def files_operation(self, args):
        action = args["operation"]
        path = Path(args["pfad"]).expanduser()
        path = (Path.home() / path).resolve()
        if any(part.startswith(".") or part.casefold() in {"keychains", "credentials", "secrets"} for part in path.parts[1:]):
            raise ValueError("Geschützter oder versteckter Pfad.")
        if action == "oeffnen":
            if path.suffix.casefold() in {".app", ".command", ".sh", ".pkg", ".dmg", ".scpt"}:
                raise ValueError("Wähle installierte Apps über das App-Werkzeug.")
            open_path(path)
            return {"geoeffnet": str(path)}
        if action == "info":
            return {"pfad": str(path), "bytes": path.stat().st_size, "ordner": path.is_dir()}
        if action == "ordner_anzeigen":
            from itertools import islice
            return {"eintraege": [p.name for p in islice(path.iterdir(), 80) if not p.name.startswith(".")]}
        if action == "ordner_anlegen":
            path.mkdir()
            return {"erstellt": str(path)}
        if action == "suchen":
            from itertools import islice
            query = args.get("text", "").casefold()
            if not query:
                raise ValueError("Ein Suchbegriff fehlt.")
            results = []
            for item in islice(path.rglob("*"), 5000):
                if query in item.name.casefold() and not any(p.startswith(".") for p in item.relative_to(path).parts):
                    results.append(str(item))
                    if len(results) >= 30:
                        break
            return {"treffer": results}
        if action in {"text_lesen", "text_anlegen"}:
            if path.suffix.casefold() not in {".txt", ".md", ".csv", ".log"}:
                raise ValueError("Wähle eine TXT-, MD-, CSV- oder LOG-Datei.")
            if action == "text_lesen":
                with path.open("rb") as stream:
                    return {"text": stream.read(8000).decode("utf-8-sig", "replace")}
            with path.open("x", encoding="utf-8") as stream:
                stream.write(args["text"][:10000])
            return {"erstellt": str(path)}
        if action in {"kopieren", "verschieben"}:
            target = (Path.home() / Path(args["ziel"]).expanduser()).resolve()
            if target.exists() or any(part.startswith(".") for part in target.parts[1:]):
                raise ValueError("Das Ziel existiert bereits oder ist versteckt.")
            if action == "verschieben":
                # macOS renamex_np(RENAME_EXCL) atomically refuses an existing target.
                import ctypes
                libc = ctypes.CDLL(None, use_errno=True)
                rename = libc.renamex_np
                rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
                if rename(os.fsencode(path), os.fsencode(target), 4) != 0:
                    raise OSError(ctypes.get_errno(), "renamex_np")
            else:
                with path.open("rb") as source, target.open("xb") as destination:
                    shutil.copyfileobj(source, destination)
            return {"ziel": str(target)}
        raise ValueError("Unbekannte Dateiaktion.")

    def utility(self, args):
        action = args["operation"]
        text = args.get("text", "")
        if action == "uhrzeit":
            return {"ortszeit": datetime.now().astimezone().isoformat(timespec="seconds")}
        if action == "speicherplatz":
            return {"frei_bytes": shutil.disk_usage(Path(text).expanduser() if text else Path.home()).free}
        if action == "webseite_oeffnen":
            url = urlsplit(text)
            if url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password:
                raise ValueError("Gib eine HTTP- oder HTTPS-Adresse an.")
            launch(text)
            return {"geoeffnet": url.hostname}
        if action == "zwischenablage_schreiben":
            board = NSPasteboard.generalPasteboard()
            board.clearContents()
            return {"kopiert": bool(board.setString_forType_(text[:4000], NSPasteboardTypeString))}
        if action == "einstellungen_oeffnen":
            launch("-a", "System Settings")
            return {"geoeffnet": "Systemeinstellungen"}
        raise ValueError("Unbekannte Hilfsfunktion.")


def attribute(element, name):
    status, value = AXUIElementCopyAttributeValue(element, name, None)
    return value if status == 0 else None


class MacUi:
    def __init__(self, resolve_window):
        self.resolve_window = resolve_window
        self.elements = {}
        self.pid = None

    async def run(self, args):
        if not AXIsProcessTrusted():
            return {"fehler": "Erlaube Rufus den Zugriff unter Datenschutz & Sicherheit → Bedienungshilfen."}
        action = args.get("operation")
        active = NSWorkspace.sharedWorkspace().frontmostApplication()
        if action in {"shortcut", "tippen"}:
            if active is None or active.processIdentifier() == int(os.environ.get("RUFUS_DESKTOP_PID", "0")):
                return {"fehler": "Bring die gewünschte App nach vorne."}
            text = args.get("text", "")
            if action == "tippen" and isinstance(text, str) and 1 <= len(text) <= 500:
                event = Quartz.CGEventCreateKeyboardEvent(None, 0, True)
                Quartz.CGEventKeyboardSetUnicodeString(event, len(text.encode("utf-16-le")) // 2, text)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
                return {"ausgefuehrt": True}
            if action == "shortcut" and self.shortcut(text):
                return {"ausgefuehrt": True}
            return {"fehler": "Die Tastenkombination ist nicht verfügbar."}
        if action == "inspect":
            target = self.resolve_window(args["fenster_id"]) if args.get("fenster_id") else active
            if target is None or target.isTerminated() or target.processIdentifier() == os.getppid():
                return {"fehler": "Wähle eine sichtbare App aus."}
            self.pid = target.processIdentifier()
            application = AXUIElementCreateApplication(self.pid)
            window = attribute(application, "AXFocusedWindow") or attribute(application, "AXMainWindow")
            if window is None:
                return {"fehler": "Die App hat kein lesbares Fenster."}
            self.elements = {}
            views = []
            candidates = [(window, 0)]
            scanned = 0
            while candidates and len(views) < 70 and scanned < 300:
                element, depth = candidates.pop()
                scanned += 1
                role = attribute(element, "AXRole") or ""
                if depth < 8:
                    candidates.extend((child, depth + 1) for child in reversed(attribute(element, "AXChildren") or []))
                if role not in {"AXButton", "AXTextField", "AXTextArea", "AXStaticText", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuItem", "AXLink"}:
                    continue
                title = attribute(element, "AXTitle") or attribute(element, "AXDescription") or ""
                if attribute(element, "AXSubrole") == "AXSecureTextField":
                    continue
                item = str(len(views) + 1)
                self.elements[item] = (element, role)
                views.append({"id": item, "typ": role, "name": str(title)[:120]})
            return {"fenster": target.localizedName(), "elemente": views}
        element = self.elements.get(args.get("element"))
        if element is None:
            return {"fehler": "Wähle ein Element aus der letzten Ansicht."}
        ref, role = element
        if action == "read":
            return {"wert": str(attribute(ref, "AXValue") or "")[:1000]}
        if action == "set_value" and role in {"AXTextField", "AXTextArea"}:
            result = AXUIElementSetAttributeValue(ref, "AXValue", args.get("text", "")[:500])
        elif action in {"invoke", "click", "select", "expand", "collapse", "toggle-on", "toggle-off"}:
            result = AXUIElementPerformAction(ref, "AXPress")
        else:
            return {"fehler": "Diese Aktion ist auf macOS für das gewählte Element nicht verfügbar."}
        self.elements = {}
        return {"ausgefuehrt": True} if result == 0 else {"fehler": "Die App hat die Aktion nicht bestätigt."}

    @staticmethod
    def shortcut(text):
        codes = dict(zip("asdfhgzxcv", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9)))
        codes.update(dict(zip("bqwerty", (11, 12, 13, 14, 15, 17, 16))))
        codes.update(dict(zip("1234567890", (18, 19, 20, 21, 23, 22, 26, 28, 25, 29))))
        codes.update(dict(zip("oiupljknm", (31, 34, 32, 35, 37, 38, 40, 45, 46))))
        codes.update(enter=36, tab=48, space=49, esc=53, backspace=51, left=123, right=124, down=125, up=126)
        flags = {"cmd": Quartz.kCGEventFlagMaskCommand, "ctrl": Quartz.kCGEventFlagMaskControl,
                 "alt": Quartz.kCGEventFlagMaskAlternate, "shift": Quartz.kCGEventFlagMaskShift}
        parts = re.sub(r"\s*\+\s*", "+", str(text).strip().lower()).split("+")
        if parts[-1] not in codes or not set(parts[:-1]) <= flags.keys():
            return False
        mask = 0
        for key in parts[:-1]:
            mask |= flags[key]
        for pressed in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, codes[parts[-1]], pressed)
            Quartz.CGEventSetFlags(event, mask)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        return True

    async def window_action(self, action):
        if not AXIsProcessTrusted():
            return {"fehler": "Erlaube Rufus den Zugriff in den macOS-Bedienungshilfen."}
        active = NSWorkspace.sharedWorkspace().frontmostApplication()
        if active is None or active.processIdentifier() == int(os.environ.get("RUFUS_DESKTOP_PID", "0")):
            return {"fehler": "Bring das gewünschte Fenster nach vorne."}
        element = AXUIElementCreateApplication(active.processIdentifier())
        window = attribute(element, "AXFocusedWindow") or attribute(element, "AXMainWindow")
        if window is None:
            return {"fehler": "Kein aktives Fenster gefunden."}
        if action in {"vollbild", "fenstermodus"}:
            value = action == "vollbild"
            if attribute(window, "AXFullScreen") == value:
                return {"ausgefuehrt": True}
            result = AXUIElementSetAttributeValue(window, "AXFullScreen", value)
        elif action == "minimieren":
            result = AXUIElementSetAttributeValue(window, "AXMinimized", True)
        elif action == "maximieren":
            button = attribute(window, "AXZoomButton")
            result = AXUIElementPerformAction(button, "AXPress") if button is not None else -1
        else:
            result = -1
        return {"ausgefuehrt": True} if result == 0 else {"fehler": "macOS hat die Fensteraktion nicht bestätigt."}


class MacScreen:
    def __init__(self, commands, publish, rufus_pid):
        self.commands = commands

    async def close(self):
        pass

    async def run(self, args):
        if args.get("operation") != "ansehen":
            return {"fehler": "Diese macOS-Version unterstützt einzelne Bildschirmbilder."}
        if not Quartz.CGPreflightScreenCaptureAccess():
            return {"fehler": "Erlaube Bildschirmaufnahme in macOS unter Datenschutz & Sicherheit."}
        try:
            frame = await asyncio.to_thread(self.capture)
        except (OSError, ValueError, subprocess.SubprocessError):
            return {"fehler": "macOS konnte das Bildschirmbild nicht aufnehmen."}
        await self.commands.put({"kind": "screen_frame", "data": frame})
        return {"status": "Bild des Hauptmonitors bereitgestellt.", "bereich": "hauptmonitor"}

    @staticmethod
    def capture():
        with tempfile.TemporaryDirectory(prefix="rufus-screen-") as directory:
            path = Path(directory) / "screen.jpg"
            subprocess.run(["/usr/sbin/screencapture", "-x", "-m", "-t", "jpg", str(path)],
                           check=True, timeout=12, capture_output=True)
            with Image.open(path) as image:
                image.thumbnail((1920, 1200))
                output = io.BytesIO()
                image.convert("RGB").save(output, "JPEG", quality=78)
                return output.getvalue()
