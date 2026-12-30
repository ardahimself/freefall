"""Bounded, foreground-only Windows actions for the Freefall voice companion."""

import asyncio
import ctypes as ct
import io
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import win32api
import win32gui
import win32process

from . import commands, instant
from .hands_commands import SHORTCUTS, BROWSER_SHORTCUTS
from .safety.gate import SafetyGate, fast_name_ok
from .types import Frame

COMBOS = (
    "control+t",
    "control+tab",
    "control+shift+tab",
    "control+f",
    "control+r",
    "alt+left",
    "alt+right",
    "control+z",
    "control+=",
    "control+-",
    "alt+tab",
    "control+c",
    "control+a",
)
assert set(COMBOS) == SHORTCUTS
BLOCKED = {
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "windowsterminal.exe",
    "conhost.exe",
    "mintty.exe",
    "consent.exe",
    "credentialuibroker.exe",
    "logonui.exe",
    "lockapp.exe",
    "keepass.exe",
    "1password.exe",
    "bitwarden.exe",
    "taskmgr.exe",
    "regedit.exe",
    "mmc.exe",
    "wsl.exe",
    "bash.exe",
}
RISK = re.compile(
    r"\b(?:gönder|sil|kaldır|öde|satın al|onayla|izin ver|yükle|parola|şifre|transfer|send|delete|pay|submit|allow|install|password|purchase|checkout|confirm)\b",
    re.I,
)
_PROTECTED_FIELD = re.compile(
    r"şifre|sifre|parola|gizli anahtar|doğrulama kod|oturum aç|kredi kart|password|passcode|credential|"
    r"\b(?:otp|pin|cvv|cvc|iban)\b|one.time.code|security code|credit card|secret key",
    re.I,
)
# Only exact, reversible toolbar functions may use UIA HelpText as their
# accessible label. A button without a known purpose must remain blocked.
_NAVIGATION = frozenset({"search", "ara", "arama", "find", "bul", "next tab", "sonraki sekme", "new tab", "yeni sekme"})


class Refusal(Exception):
    pass


@dataclass(frozen=True)
class Target:
    hwnd: int
    pid: int
    app: str


def foreground():
    return window_target(win32gui.GetForegroundWindow())


def window_target(hwnd):
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        handle = win32api.OpenProcess(0x1000, False, pid)
        try:
            app = Path(win32process.GetModuleFileNameEx(handle, 0)).name.lower()
        finally:
            handle.Close()
        if not app or pid == os.getpid() or app in BLOCKED:
            return None
        return Target(hwnd, pid, app)
    except Exception:
        return None


class Native:
    def __init__(self, path):
        self.dll = ct.CDLL(str(path))
        base = [ct.c_size_t, ct.c_uint32, ct.c_uint32]
        for name, types, result in [
            ("epoch", [], ct.c_uint32),
            ("hotkeys", [], ct.c_uint32),
            ("cancel", [], None),
            ("monitor", [], ct.c_bool),
            ("stop_monitor", [], None),
            ("ready", [], ct.c_bool),
            ("shortcut", [*base, ct.c_uint32], ct.c_bool),
            ("dictate", [*base, ct.c_void_p, ct.c_size_t], ct.c_bool),
            ("pointer", [*base, ct.c_int, ct.c_int, ct.c_int, ct.c_int], ct.c_bool),
        ]:
            func = getattr(self.dll, name)
            func.argtypes, func.restype = types, result
            setattr(self, name, func)
        self.thread = threading.Thread(target=self.monitor, daemon=True, name="Freefall Win32")
        self.thread.start()
        for _ in range(100):
            if self.ready():
                return
            time.sleep(0.01)
        self.stop_monitor()
        raise Refusal("Windows acil durdurma kısayolu başlatılamadı.")

    def close(self):
        self.stop_monitor()
        self.thread.join(1)


class Inspection:
    """Query accessibility metadata only, never read the contents of an edit control."""

    def __init__(self):
        import comtypes.client as client

        self.module = client.GetModule("UIAutomationCore.dll")
        self.uia = client.CreateObject(self.module.CUIAutomation, interface=self.module.IUIAutomation)

    def scroll_pattern(self, target):
        u = self.uia
        m = self.module
        root = u.ElementFromHandle(target.hwnd)
        cond = u.CreatePropertyCondition(m.UIA_IsScrollPatternAvailablePropertyId, True)
        items = root.FindAll(m.TreeScope_Subtree, cond)
        choices = []
        for n in range(min(items.Length, 64)):
            item = items.GetElement(n)
            if item.CurrentIsPassword or not item.CurrentIsEnabled or item.CurrentIsOffscreen:
                continue
            if item.CurrentProcessId != target.pid:
                continue
            rect = item.CurrentBoundingRectangle
            pattern = item.GetCurrentPattern(m.UIA_ScrollPatternId).QueryInterface(m.IUIAutomationScrollPattern)
            if pattern.CurrentVerticallyScrollable:
                choices.append(((rect.right - rect.left) * (rect.bottom - rect.top), pattern, rect))
        if not choices:
            raise Refusal("Bu pencerede arka planda kaydırılabilen bir alan bulamadım.")
        return max(choices, key=lambda item: item[0])[1:]

    def inspect(self, point=None, typing=False):
        try:
            element = (
                self.uia.ElementFromPoint(self.module.tagPOINT(*point))
                if point is not None
                else self.uia.GetFocusedElement()
            )
            if not element or element.CurrentIsPassword:
                raise Refusal("Korumalı alanda işlem yapılmadı.")
            if point is None and not typing:
                return ""
            if not element.CurrentIsEnabled or element.CurrentIsOffscreen:
                raise Refusal("Hedef denetim görünür veya etkin değil.")
            if typing and (
                not element.CurrentHasKeyboardFocus or element.CurrentControlType not in (50004, 50030, 50003)
            ):
                raise Refusal("Yazmak için düzenlenebilir bir alan seç.")
            role = element.CurrentControlType
            label = str(element.CurrentName or "").strip()
            if _PROTECTED_FIELD.search(label):
                raise Refusal("Bu alan kimlik bilgisi veya ödeme bilgisi içerebilir.")
            if typing:
                kind = {50004: "edit", 50030: "document", 50003: "combo box"}[role]
                return f"{kind} {label[:120]}".strip()
            if RISK.search(label):
                raise Refusal("Hassas düğmeye basılmadı. Bu işlemi kendin tamamla.")
            if label:
                return label[:180]
            # Some Windows controls (in particular native Edit controls) have
            # no accessible name. A visible, focusable Edit is a focus target,
            # never proof that an unknown button is safe. Do not read Value.
            if role in (50004, 50000):
                help_text = str(element.CurrentHelpText or "").strip()
                identifier = str(element.CurrentAutomationId or "")
                if any(RISK.search(s) or _PROTECTED_FIELD.search(s) for s in (help_text, identifier)):
                    raise Refusal("Korumalı alanda işlem yapılmadı.")
                if role == 50004 and element.CurrentIsKeyboardFocusable and (not help_text or fast_name_ok(help_text)):
                    return f"edit {help_text}".strip()
                if role == 50000 and help_text.casefold() in _NAVIGATION:
                    return f"button {help_text}"
            return ""
        except Refusal:
            raise
        except Exception as exc:
            raise Refusal("Hedef alanı doğrulayamadım.") from exc


def show_desktop():
    # Win+D toggles the old windows back on a repeated request. MinimizeAll
    # always goes in the direction the user asked for, including on a retry.
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        Dispatch("Shell.Application").MinimizeAll()
    finally:
        pythoncom.CoUninitialize()


def launch(app):
    system = Path(os.environ["SystemRoot"])
    files = {
        "calculator": system / "System32/calc.exe",
        "notepad": system / "System32/notepad.exe",
        "explorer": system / "explorer.exe",
    }
    if app in ("chrome", "edge", "firefox"):
        relative = {
            "firefox": "Mozilla Firefox/firefox.exe",
            "chrome": "Google/Chrome/Application/chrome.exe",
            "edge": "Microsoft/Edge/Application/msedge.exe",
        }[app]
        for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if key in os.environ and (path := Path(os.environ[key]) / relative).is_file():
                files[app] = path
                break
    if app not in files or not files[app].is_file():
        raise Refusal("Bu uygulama bulunamadı.")
    subprocess.Popen([str(files[app])], cwd=str(files[app].parent), close_fds=True)


def capture(target):
    from PIL import ImageGrab

    # Clip to the foreground window on its current monitor, including negative virtual origins.
    outer = win32gui.GetWindowRect(target.hwnd)
    left, top = win32gui.ClientToScreen(target.hwnd, (0, 0))
    _, _, cw, ch = win32gui.GetClientRect(target.hwnd)
    right, bottom = left + cw, top + ch
    bounds = win32api.GetMonitorInfo(win32api.MonitorFromWindow(target.hwnd, 2))["Monitor"]
    x, y = max(left, bounds[0]), max(top, bounds[1])
    w, h = min(right, bounds[2]) - x, min(bottom, bounds[3]) - y
    if min(w, h) < 48 or win32gui.IsIconic(target.hwnd):
        raise Refusal("Pencere görünür değil.")
    if window_target(target.hwnd) != target:
        raise Refusal("Pencere değişti.")
    try:
        # Request the client area of this HWND only. Do not fall back
        # to the desktop if a protected or accelerated app refuses to paint.
        image = ImageGrab.grab(window=target.hwnd)
    except OSError as exc:
        raise Refusal("Windows bu pencerenin görüntüsünü sağlayamadı.") from exc
    if image.size != (cw, ch) or window_target(target.hwnd) != target or win32gui.GetWindowRect(target.hwnd) != outer:
        raise Refusal("Pencere boyutunu doğrulayamadım.")
    image = image.crop((x - left, y - top, x - left + w, y - top + h))
    if max(b - a for a, b in image.getextrema()) < 5:
        raise Refusal("Uygulama boş görüntü döndürdü. Başka bir pencere seç.")
    image.thumbnail((1280, 1280))
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=82)
    return Frame(
        buf.getvalue(),
        image.width,
        image.height,
        time.monotonic(),
        meta={"box": (x, y, w, h), "window": outer},
    )


async def frame_for(desktop, target, ticket):
    desktop.check(target, ticket)
    try:
        async with asyncio.timeout(3):
            frame = await asyncio.to_thread(capture, target)
    except TimeoutError as exc:
        raise Refusal("Pencere zamanında yanıt vermedi.") from exc
    desktop.check(target, ticket)
    return frame


def coordinate(frame, x, y):
    l, t, w, h = frame.meta["box"]
    if not (0 <= x < frame.width and 0 <= y < frame.height):
        raise Refusal("Hedef pencerenin dışında.")
    return l + min(w - 1, int((x + 0.5) * w / frame.width)), t + min(h - 1, int((y + 0.5) * h / frame.height))


async def guide(desktop, target, ticket, text, mark):
    """Ask for a suggestion, but never give the planner a path to execute it."""
    from . import hands_codex

    desktop.check(target, ticket)
    desktop.inspect()
    frame = await frame_for(desktop, target, ticket)
    line = await hands_codex.step(text, frame, [], guide=True)
    desktop.check(target, ticket)
    cmd = commands.parse_line(line, width=frame.width, height=frame.height)
    if isinstance(cmd, commands.Command) and cmd.verb in ("say", "done"):
        return cmd.args["text"]
    if isinstance(cmd, commands.Command) and cmd.verb == "click":
        xy = (cmd.args["x"], cmd.args["y"])
        if not still_current(frame, await frame_for(desktop, target, ticket), xy):
            raise Refusal("Ekran değişti. Yeniden işaretlememi iste.")
        point = coordinate(frame, *xy)
        desktop.check(target, ticket)
        mark(point)
        return "Hedefi işaretledim. Tıklama yapılmadı."
    raise Refusal("Bu hedefi ekranda bulamadım.")


def still_current(before, after, pixel=None):
    """Reject layout changes while the planner was working, especially around click targets."""
    from PIL import Image, ImageChops, ImageStat

    if before.meta["box"] != after.meta["box"] or before.meta["window"] != after.meta["window"]:
        return False
    a = Image.open(io.BytesIO(before.jpeg)).convert("L")
    b = Image.open(io.BytesIO(after.jpeg)).convert("L")
    if a.size != b.size:
        return False
    diff = ImageChops.difference(a, b)
    if ImageStat.Stat(diff).mean[0] > 8:
        return False
    if pixel is not None:
        x, y = pixel
        crop = diff.crop((max(0, x - 24), max(0, y - 18), min(a.width, x + 25), min(a.height, y + 19)))
        if ImageStat.Stat(crop).mean[0] > 4:
            return False
    return True


class Desktop:
    def __init__(self, native, inspection):
        self.io = native
        self.inspection = inspection
        self.inspect = inspection.inspect
        self.gate = SafetyGate(platform="windows", live=True)

    async def background_scroll(self, target, ticket, amount):
        def check():
            if not target or not self.io.ready() or ticket != self.io.epoch() or window_target(target.hwnd) != target:
                raise Refusal("Sabitlenen pencere kapandı veya işlem kesildi.")

        check()
        try:
            # A UIA Scroll() provider may activate its window. Use UIA only
            # to observe the exact scroll area and verify the final movement.
            pattern, rect = self.inspection.scroll_pattern(target)
            x, y = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
            hwnd = target.hwnd
            for _ in range(10):
                local = win32gui.ScreenToClient(hwnd, (x, y))
                child = win32gui.ChildWindowFromPointEx(hwnd, local, 7)
                if not child or child == hwnd:
                    break
                hwnd = child
            packed = (x & 0xFFFF) | ((y & 0xFFFF) << 16)
            delta = ((-120 if amount > 0 else 120) & 0xFFFF) << 16
            initial = pattern.CurrentVerticalScrollPercent
            for _ in range(min(10, abs(amount))):
                check()
                if hwnd != target.hwnd and not win32gui.IsChild(target.hwnd, hwnd):
                    raise Refusal("Kaydırılacak alan değişti.")
                if win32process.GetWindowThreadProcessId(hwnd)[1] != target.pid:
                    raise Refusal("Uygulama değişti.")
                win32gui.PostMessage(hwnd, 0x020A, delta, packed)
                await asyncio.sleep(0.055)
            if pattern.CurrentVerticalScrollPercent == initial:
                raise Refusal("Pencere kaymadı. Kaydırma sınırına ulaşmış olabilirsin.")
        except Refusal:
            raise
        except Exception as exc:
            raise Refusal("Windows bu alanda arka plan kaydırmasına izin vermedi.") from exc

    def check(self, target, ticket):
        if not self.io.ready() or self.io.epoch() != ticket or not target or target != foreground():
            raise Refusal("Odak değişti veya işlem kesildi.")

    async def execute(self, target, ticket, kind, arg, point=None, frame=None):
        from .hands_plan import WEB, browser_url

        if kind in {"desktop", "launch"} | (WEB - {"research"}) and frame is None:
            if not self.io.ready() or self.io.epoch() != ticket:
                raise Refusal("İşlem kesildi.")
            if kind == "desktop":
                show_desktop()
            elif kind == "launch":
                launch(arg)
            else:
                os.startfile(browser_url(kind, arg))
            return
        self.check(target, ticket)
        under = ""
        if kind == "shortcut" and arg in COMBOS:
            if arg in BROWSER_SHORTCUTS and not instant.is_browser(target.app):
                raise Refusal("Önce bir tarayıcı seç.")
            line = "press " + arg
        elif kind == "dictate" and arg and arg.isprintable() and len(arg.encode("utf-16-le")) <= 960:
            under = self.inspect(typing=True)
            line = "type " + commands.quote(arg)
        elif kind in ("scroll", "click"):
            point = point or win32gui.GetCursorPos()
            if kind == "scroll":
                steps = max(-10, min(10, int(arg)))
                line = f"scroll 0 0 0 {steps * 120}"
            else:
                under = self.inspect(point)
                if frame is not None and not under:
                    raise Refusal("Ekrandaki düğme doğrulanamadı.")
                line = {"right": "click 0 0 right", "left": "click 0 0", "double": "double 0 0"}[arg]
        else:
            raise Refusal("Bu işlem desteklenmiyor.")
        cmd = commands.parse_line(line)
        if not isinstance(cmd, commands.Command):
            raise Refusal("Komut geçersiz.")
        verdict = await self.gate.assess(cmd, frame, under=under, app=target.app)
        requires_user = verdict.action == "confirm"
        if (await self.gate.finalize(cmd, verdict)).action != "allow":
            if requires_user:
                raise Refusal("Bu adım onay gerektiriyor. Uygulamada kendin tamamla.")
            raise Refusal("Güvenlik denetimi bu işlemi durdurdu.")
        self.check(target, ticket)
        if frame is not None and (
            time.monotonic() - frame.t > 22 or win32gui.GetWindowRect(target.hwnd) != frame.meta["window"]
        ):
            raise Refusal("Ekran değişti. İsteğini tekrarla.")
        args = (target.hwnd, target.pid, ticket)
        if kind == "shortcut":
            ok = self.io.shortcut(*args, COMBOS.index(arg))
        elif kind == "dictate":
            data = arg.encode("utf-16-le")
            ok = self.io.dictate(*args, ct.create_string_buffer(data), len(data) // 2)
        else:
            mode = 0 if kind == "scroll" else {"left": 1, "right": 2, "double": 3}[arg]
            ok = self.io.pointer(*args, *point, mode, steps if mode == 0 else 0)
        if not ok:
            raise Refusal("İşlem kesildi. İmleç etkin pencerenin üzerinde olmalı.")

    async def screen_task(self, target, ticket, text, notify):
        from . import hands_codex

        history = []
        refreshes = 0
        for _ in range(10):
            self.check(target, ticket)
            self.inspect()
            frame = await frame_for(self, target, ticket)
            original_pointer = win32gui.GetCursorPos()
            self.check(target, ticket)
            line = await hands_codex.step(text, frame, history)
            self.check(target, ticket)
            cmd = commands.parse_line(line, width=frame.width, height=frame.height)
            if not isinstance(cmd, commands.Command) or (line in history[-2:] and cmd.verb != "scroll"):
                raise Refusal("Güvenli bir sonraki adım bulunamadı.")
            a = cmd.args
            if cmd.verb in ("say", "done"):
                return a.get("text", "") or "Tamamlandı."
            if cmd.verb == "press":
                kind, arg = "shortcut", "+".join(a["keys"]).replace("option+", "alt+")
            elif cmd.verb == "type":
                kind, arg = "dictate", a["text"]
            elif cmd.verb == "scroll" and a["dx"] == 0 and a["dy"]:
                kind, arg = "scroll", str((1 if a["dy"] > 0 else -1) * max(1, round(abs(a["dy"]) / 120)))
            elif cmd.verb == "click":
                kind, arg = "click", a["button"]
            else:
                raise Refusal("Bu adım otomatik uygulanamaz.")
            point = coordinate(frame, a["x"], a["y"]) if kind in ("click", "scroll") else None
            if point is not None and max(abs(a - b) for a, b in zip(win32gui.GetCursorPos(), original_pointer)) > 4:
                raise Refusal("İmleci hareket ettirdin. Denetim sende.")
            pixel = (a["x"], a["y"]) if kind == "click" else None
            current = await frame_for(self, target, ticket)
            # A long model turn need not fail on a static window. Renew the
            # timestamp only for a byte-identical recapture of the same target.
            expired = time.monotonic() - frame.t > 22
            if not still_current(frame, current, pixel) or (expired and frame.jpeg != current.jpeg):
                if refreshes < 2:
                    refreshes += 1
                    notify("Pencere değişti. Yeniden kontrol ediyorum…")
                    await asyncio.sleep(0.35)
                    continue
                raise Refusal("Pencere içeriği değişti. İsteğini tekrarla.")
            if point is not None and max(abs(a - b) for a, b in zip(win32gui.GetCursorPos(), original_pointer)) > 4:
                raise Refusal("İmleci hareket ettirdin. Denetim sende.")
            label = {"click": "Tıklama", "scroll": "Kaydırma", "dictate": "Yazma", "shortcut": "Kısayol"}[kind]
            notify(f"Adım {len(history) + 1} · {label}")
            await self.execute(target, ticket, kind, arg, point, current if expired else frame)
            history.append(line)
            await asyncio.sleep(0.38)
        return "Adım sınırına ulaştım. Sonucu doğrulayamadım."
