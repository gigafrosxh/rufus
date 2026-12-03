"""On-request screen capture for Gemini Live. Images stay in memory."""
import asyncio
import ctypes
import io
from ctypes import wintypes

from PIL import Image, ImageGrab

from winapp_ui import foreground


def desktop_is_unlocked():
    user32 = ctypes.windll.user32
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    desktop = user32.OpenInputDesktop(0, False, 0x0001)
    if not desktop:
        return False
    try:
        name = ctypes.create_unicode_buffer(128)
        size = wintypes.DWORD()
        return bool(user32.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name), ctypes.byref(size))
                    and name.value.casefold() == "default")
    finally:
        user32.CloseDesktop(desktop)


def jpeg_bytes(image):
    if image.width < 5 or image.height < 5:
        raise ValueError("Der Bildausschnitt ist zu klein.")
    image.thumbnail((1920, 1200), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.convert("RGB").save(output, "JPEG", quality=78, optimize=True)
    return output.getvalue(), image.size


def window_bounds(target):
    dwm = ctypes.windll.dwmapi
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
    rect = wintypes.RECT()
    if dwm.DwmGetWindowAttribute(target[0], 9, ctypes.byref(rect), ctypes.sizeof(rect)):
        raise ValueError("Das aktive Fenster kann nicht aufgenommen werden.")
    if rect.right - rect.left < 5 or rect.bottom - rect.top < 5:
        raise ValueError("Das aktive Fenster ist gerade nicht sichtbar.")
    return rect.left, rect.top, rect.right, rect.bottom


def capture(scope, target):
    if not desktop_is_unlocked():
        raise ValueError("Die Bildschirmansicht braucht einen entsperrten Desktop.")
    bounds = None
    if scope == "aktives_fenster":
        if foreground() != target:
            raise ValueError("Das ausgewählte Vordergrundfenster hat gewechselt.")
        bounds = window_bounds(target)
    image = ImageGrab.grab(bbox=bounds, all_screens=True)
    if not desktop_is_unlocked() or (target is not None and foreground() != target):
        raise ValueError("Die Bildschirmansicht wurde durch einen Desktopwechsel beendet.")
    if bounds is not None and window_bounds(target) != bounds:
        raise ValueError("Das Fenster wurde während der Aufnahme verschoben.")
    data, size = jpeg_bytes(image)
    return data, bounds, size


class ScreenView:
    def __init__(self, commands, publish, rufus_pid):
        self.commands = commands
        self.publish = publish
        self.rufus_pid = rufus_pid
        self.stream = None
        self.stopped = None
        self.snapshot = None

    async def close(self):
        if self.stream is not None:
            current, self.stream = self.stream, None
            was_active = not self.stopped.is_set()
            self.stopped.set()
            current.cancel()
            await asyncio.gather(current, return_exceptions=True)
            if was_active:
                self.publish({"kind": "screen_share_off"})

    async def run(self, args):
        operation = args.get("operation")
        if operation == "freigabe_beenden":
            await self.close()
            return {"status": "Bildschirmfreigabe beendet."}
        if operation not in {"ansehen", "freigabe_starten"}:
            return {"fehler": "Unbekannte Bildschirmaktion."}
        scope = args.get("bereich", "aktives_fenster")
        if scope not in {"aktives_fenster", "alle_monitore"}:
            return {"fehler": "Wähle aktives_fenster oder alle_monitore."}
        target = foreground() if scope == "aktives_fenster" else None
        if scope == "aktives_fenster" and (target is None or target[1] == self.rufus_pid):
            return {"fehler": "Bring das Fenster nach vorne, das Rufus ansehen soll."}
        try:
            frame, bounds, size = await asyncio.to_thread(capture, scope, target)
        except (OSError, ValueError) as error:
            return {"fehler": str(error)}
        if operation == "freigabe_starten":
            await self.close()
            self.stopped = asyncio.Event()
            self.publish({"kind": "screen_share_on"})
            self.stream = asyncio.create_task(self.share(scope, target, self.stopped))
        if operation == "ansehen":
            self.snapshot = (target, bounds, size, asyncio.get_running_loop().time()) if target else None
            return {"status": "Das aktuelle Bild wurde bereitgestellt.", "bereich": scope,
                    "bild_breite": size[0], "bild_hoehe": size[1], "_image": frame}
        await self.commands.put({"kind": "screen_frame", "data": frame, "stopped": self.stopped})
        return {"status": "Die Bildschirmfreigabe ist aktiv.", "bereich": scope}

    async def share(self, scope, target, stopped):
        try:
            while True:
                await asyncio.sleep(1)
                frame, _, _ = await asyncio.to_thread(capture, scope, target)
                await self.commands.put({"kind": "screen_frame", "data": frame, "stopped": stopped})
        except (OSError, ValueError):
            self.publish({"kind": "tool_status", "text": "Bildschirmfreigabe beendet: Das Zielfenster oder der Desktop ist nicht mehr verfügbar."})
        finally:
            if not stopped.is_set():
                stopped.set()
                self.publish({"kind": "screen_share_off"})

    def consume_point(self, x, y):
        snapshot, self.snapshot = self.snapshot, None
        if snapshot is None or asyncio.get_running_loop().time() - snapshot[3] > 25:
            raise ValueError("Sieh dir zuerst das aktive Fenster erneut an.")
        target, bounds, (width, height), _ = snapshot
        if not desktop_is_unlocked() or foreground() != target or window_bounds(target) != bounds:
            raise ValueError("Das Fenster hat sich seit der letzten Aufnahme geändert.")
        if not (isinstance(x, int) and isinstance(y, int) and 0 <= x < width and 0 <= y < height):
            raise ValueError("Die Position liegt außerhalb des Fensterbildes.")
        left, top, right, bottom = bounds
        return target, left + x * (right - left) // width, top + y * (bottom - top) // height
