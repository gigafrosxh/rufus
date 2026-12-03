"""Run an allowlisted subset of Microsoft WinApp UI against the foreground window."""
import asyncio
import ctypes
import json
import os
import re
import subprocess
from ctypes import wintypes
from pathlib import Path


VERSION = "0.8.0"
MAX_ELEMENTS = 70
ACTIVATE = frozenset({"invoke", "select", "expand", "collapse", "toggle-on", "toggle-off"})
KEY = re.compile(r"(?:[a-z0-9]|f(?:[1-9]|1[0-2])|enter|esc|tab|space|backspace|delete|home|end|pageup|pagedown|left|right|up|down)")
MODIFIERS = {"ctrl", "alt", "shift"}
SYSTEM_SHORTCUTS = {"win+d", "win+e", "win+left", "win+right", "win+up", "win+down"}


def normalize_shortcut(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 85:
        raise ValueError("Gib eine Tastenkombination wie Strg+S an.")
    combo = re.sub(r"\s*\+\s*", "+", value.strip().casefold())
    parts = combo.replace("strg", "ctrl").replace("umschalt", "shift").split("+")
    result = "+".join(parts)
    if result in SYSTEM_SHORTCUTS:
        return result
    modifiers = parts[:-1]
    if (len(parts) > 4 or len(set(modifiers)) != len(modifiers)
        or not set(modifiers) <= MODIFIERS or not KEY.fullmatch(parts[-1])):
        raise ValueError("Diese Tastenkombination wird nicht unterstützt.")
    return result


def foreground():
    user32 = ctypes.windll.user32
    get_window = user32.GetForegroundWindow
    get_window.restype = wintypes.HWND
    get_owner = user32.GetWindowThreadProcessId
    get_owner.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    get_owner.restype = wintypes.DWORD
    window = get_window()
    process = wintypes.DWORD()
    if not window or not get_owner(window, ctypes.byref(process)):
        return None
    return int(window), process.value


class WinAppUi:
    def __init__(self, resolve_window=None):
        self.target = None
        self.window_id = None
        self.resolve_window = resolve_window
        self.elements = {}
        self.lock = asyncio.Lock()
        self.rufus_pid = int(os.environ.get("RUFUS_DESKTOP_PID", "0"))
        self.executable = (
            Path(os.environ["LOCALAPPDATA"]) / "RufusAssistant" / "WinAppCli" / VERSION / "winapp.exe"
        )

    async def command(self, operation, window, *arguments):
        environment = dict(os.environ, WINAPP_CLI_TELEMETRY_OPTOUT="1")
        process = await asyncio.create_subprocess_exec(
            str(self.executable), "ui", operation, "--window", str(window), "--json", *arguments,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=environment, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=8)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            if process.returncode is None:
                process.kill()
            await process.wait()
            raise

        try:
            result = json.loads(stdout.decode("utf-8-sig"))
        except (UnicodeError, ValueError):
            result = {}
        if process.returncode != 0:
            try:
                error = json.loads(stderr.decode("utf-8-sig"))
            except (UnicodeError, ValueError):
                error = result
            if isinstance(error, dict) and isinstance(error.get("error"), dict):
                error = error["error"]
            code = (error.get("errorCode") or error.get("code")) if isinstance(error, dict) else None
            details = error.get("details", "") if isinstance(error, dict) else ""
            if details == "AppNotFoundException":
                raise RuntimeError("Das Zielfenster ist geschlossen, unsichtbar oder für WinApp UI nicht erreichbar.")
            if code in {"access_denied", "elevation_required"}:
                raise RuntimeError("Windows verweigert dieser Rufus-Sitzung den Zugriff auf das Zielfenster.")
            if isinstance(code, str) and code.replace("_", "").isalnum() and len(code) < 70:
                raise RuntimeError("WinApp UI meldet „" + code + "“.")
            raise RuntimeError("WinApp UI konnte das Element nicht eindeutig lesen oder bedienen.")
        if not isinstance(result, dict):
            raise RuntimeError("WinApp UI hat keinen lesbaren Zustand zurückgegeben.")
        return result

    async def run(self, args):
        async with self.lock:
            try:
                return await self.apply(args)
            except asyncio.TimeoutError:
                return {"fehler": "Windows hat innerhalb von acht Sekunden nicht geantwortet."}
            except (OSError, RuntimeError) as error:
                message = str(error) if isinstance(error, RuntimeError) else "WinApp UI konnte nicht starten."
                return {"fehler": message}

    async def apply(self, args):
        operation = args.get("operation")
        if not self.executable.is_file():
            return {"fehler": "Microsoft WinApp CLI ist für Rufus noch nicht installiert."}
        window_id = args.get("fenster_id") if operation == "inspect" else self.window_id
        if window_id and not self.resolve_window:
            return {"fehler": "Fenster-ID ist ohne Fensterliste nicht verfügbar."}
        resolve = (lambda: self.resolve_window(window_id)) if window_id else foreground
        current = resolve()
        if not current or current[1] == self.rufus_pid:
            return {"fehler": "Wähle ein sichtbares Zielfenster aus der Fensterliste oder bring es nach vorne."}
        if operation == "inspect":
            self.target = None
            self.elements = {}
            window = await self.command("inspect", current[0], "--depth", "7", "--hide-disabled", "--hide-offscreen")
            if resolve() != current:
                return {"fehler": "Das Zielfenster hat gewechselt."}
            self.window_id = window_id
            return self.remember(current, window)
        if operation in {"shortcut", "tippen"}:
            if foreground() != current:
                return {"fehler": "Tastaturaktionen brauchen das Zielfenster im Vordergrund."}
            text = args.get("text")
            try:
                if operation == "shortcut":
                    keys = normalize_shortcut(text)
                    extra = ("--allow-system-keys",) if keys in SYSTEM_SHORTCUTS else ()
                else:
                    if not isinstance(text, str) or not 1 <= len(text) <= 500:
                        raise ValueError("Gib einen Text mit 1 bis 500 Zeichen an.")
                    keys, extra = text, ("--verbatim",)
            except ValueError as error:
                return {"fehler": str(error)}
            await self.command("send-keys", current[0], "--via", "send-input", *extra, "--", keys)
            self.elements = {}
            return {"ausgefuehrt": True, "hinweis": "Prüfe die Wirkung im Zielfenster."}
        if current != self.target:
            return {"fehler": "Das aktive Fenster hat gewechselt. Untersuche es erneut."}
        element = self.elements.get(args.get("element", ""))
        if element is None:
            return {"fehler": "Verwende eine Element-ID aus der letzten Fensteransicht."}
        selector, control_type, editable = element
        options = ("--type", control_type)
        if operation == "read":
            result = await self.command("get-value", current[0], *options, "--", selector)
            value = result.get("text", result.get("value", ""))
            return {"wert": str(value)[:1000]}
        if operation == "set_value" and editable:
            value = args.get("text")
            if not isinstance(value, str) or not 1 <= len(value) <= 500:
                return {"fehler": "Das Feld erwartet einen Text mit 1 bis 500 Zeichen."}
            await self.command("set-value", current[0], *options, "--", selector, value)
        elif operation in {"click", "double_click", "right_click"}:
            if foreground() != current:
                return {"fehler": "Mausaktionen brauchen das Zielfenster im Vordergrund."}
            modifier = {"click": (), "double_click": ("--double",), "right_click": ("--right",)}[operation]
            await self.command("click", current[0], *options, *modifier, "--", selector)
        elif operation == "scroll":
            direction = args.get("text")
            if direction not in {"up", "down", "left", "right"}:
                return {"fehler": "Gib up, down, left oder right als Scrollrichtung an."}
            await self.command("scroll", current[0], *options, "--direction", direction, "--", selector)
        elif operation in ACTIVATE:
            await self.command("invoke", current[0], *options, "--action", operation, "--", selector)
        else:
            return {"fehler": "Diese Aktion ist für das gewählte Element nicht verfügbar."}
        self.elements = {}
        return {"ausgefuehrt": True, "hinweis": "Untersuche das Fenster erneut, um die Wirkung zu prüfen."}

    def remember(self, target, result):
        windows = result.get("windows", [])
        window = next((item for item in windows if item.get("hwnd") == target[0]), None)
        if window is None:
            return {"fehler": "Das Zielfenster liefert keine lesbaren Windows-Bedienelemente."}
        visible = []
        pending = list(reversed(window.get("elements", [])))
        while pending and len(visible) < MAX_ELEMENTS:
            item = pending.pop()
            pending.extend(reversed(item.get("children", [])))
            selector, control_type = item.get("selector"), item.get("type")
            if not selector or control_type in {"Window", "TitleBar"}:
                continue
            if control_type in {"Pane", "Document", "Group"} and not item.get("isScrollable"):
                continue
            if item.get("isPassword") or item.get("isOffscreen") or item.get("isEnabled") is False:
                continue
            if any(word in ((item.get("name") or "") + " " + (item.get("automationId") or "")).casefold()
                   for word in ("password", "passwort", "kennwort", "api key", "api-schlüssel")):
                continue
            element_id = str(len(visible) + 1)
            editable = bool(item.get("isEditable"))
            self.elements[element_id] = (selector, control_type, editable)
            entry = {"id": element_id, "typ": control_type, "name": (item.get("name") or "")[:120]}
            if not entry["name"] and item.get("automationId"):
                entry["name"] = item["automationId"][:120]
            if editable:
                entry["editierbar"] = True
            if item.get("isInvokable"):
                entry["aufrufbar"] = True
            for key in ("toggleState", "expandCollapseState", "isSelected"):
                if key in item:
                    entry[key] = item[key]
            visible.append(entry)
        self.target = target
        return {"fenster": window.get("title", "")[:160], "elemente": visible, "gekuerzt": bool(pending)}
