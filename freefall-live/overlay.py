"""Claude's visible cursor and a small friendly card with what it is doing.

Runs as its own process. Reads one JSON object per line on stdin and exits when
the pipe closes, so it can never outlive the server. It only draws: it has no
way to click, type or read the screen. Drawn with Pillow into layered windows,
which gives soft edges and shadows over any background.
"""

import ctypes as ct
import json
import math
import queue
import sys
import threading
import time
from collections import deque
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path

import win32gui
from PIL import Image, ImageDraw, ImageFilter, ImageFont

_vendor = Path(__file__).resolve().parent / "vendor"
if _vendor.is_dir():
    sys.path.insert(0, str(_vendor))
from freefall._win32 import ensure_dpi_aware  # noqa: E402

CARD, EDGE, TEXT, MUTED, KEYCAP = "#FFF9F3", "#F1DFD1", "#3B2F2A", "#7D6D63", "#F6E9DE"
COLORS = {"working": "#F0906C", "waiting": "#F3BC55", "stopped": "#E79AA2", "message": "#8FBCEB"}
TITLES = {
    "working": "Claude çalışıyor",
    "waiting": "Sana bir sorum var",
    "stopped": "Durdum",
    "message": "Claude",
}
HINTS = {"waiting": "“evet” ya da “hayır” de", "stopped": "“devam et” de", "message": ""}
HIDE_AFTER = {"working": 25.0, "waiting": 180.0, "stopped": 25.0, "message": 25.0}
ROWS = {"waiting": 5, "message": 12}  # how many rows the newest text may take
SMOOTH = 4  # shapes are drawn this much larger, then scaled down

user32 = ct.WinDLL("user32")
gdi32 = ct.WinDLL("gdi32")
_P = ct.c_void_p
for _dll, _name, _result, _args in (
    (user32, "MonitorFromPoint", _P, [wintypes.POINT, wintypes.DWORD]),
    (user32, "GetMonitorInfoW", ct.c_int, [_P, _P]),
    (user32, "GetDC", _P, [_P]),
    (user32, "ReleaseDC", ct.c_int, [_P, _P]),
    (user32, "SetWindowPos", ct.c_int, [_P, _P, ct.c_int, ct.c_int, ct.c_int, ct.c_int, ct.c_uint]),
    (user32, "UpdateLayeredWindow", ct.c_int, [_P, _P, _P, _P, _P, _P, wintypes.DWORD, _P, wintypes.DWORD]),
    (gdi32, "CreateCompatibleDC", _P, [_P]),
    (gdi32, "CreateDIBSection", _P, [_P, _P, ct.c_uint, _P, _P, wintypes.DWORD]),
    (gdi32, "SelectObject", _P, [_P, _P]),
    (gdi32, "DeleteObject", ct.c_int, [_P]),
    (gdi32, "DeleteDC", ct.c_int, [_P]),
):
    _call = getattr(_dll, _name)
    _call.restype, _call.argtypes = _result, _args


class MonitorInfo(ct.Structure):
    _fields_ = [("size", wintypes.DWORD), ("full", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


class BitmapHeader(ct.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD),
        ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 6),
    ]  # fmt: skip


def work_area(x, y):
    info = MonitorInfo(size=ct.sizeof(MonitorInfo))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2), ct.byref(info))
    return info.work


class Layer:
    """A picture on the screen. Never takes focus, never receives a click, never appears in Alt+Tab."""

    def __init__(self):
        # LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW | TOPMOST, WS_POPUP
        style = 0x80000 | 0x20 | 0x08000000 | 0x80 | 0x8
        self.hwnd = win32gui.CreateWindowEx(style, "Static", "", 0x80000000, 0, 0, 1, 1, 0, 0, 0, None)
        self.visible = False

    def show(self, image, x, y, alpha=1.0):
        width, height = image.size
        r, g, b, a = image.convert("RGBa").split()  # premultiplied, as Windows wants it
        data = Image.merge("RGBA", (b, g, r, a)).tobytes()
        screen = user32.GetDC(None)
        dc = gdi32.CreateCompatibleDC(screen)
        header = BitmapHeader(ct.sizeof(BitmapHeader), width, -height, 1, 32)
        bits = _P()
        bitmap = gdi32.CreateDIBSection(dc, ct.byref(header), 0, ct.byref(bits), None, 0)
        old = gdi32.SelectObject(dc, bitmap)
        ct.memmove(bits, data, len(data))
        where, size, origin = wintypes.POINT(int(x), int(y)), wintypes.SIZE(width, height), wintypes.POINT(0, 0)
        blend = (ct.c_ubyte * 4)(0, 0, max(0, min(255, int(alpha * 255))), 1)
        user32.UpdateLayeredWindow(
            self.hwnd, screen, ct.byref(where), ct.byref(size), dc, ct.byref(origin), 0, ct.byref(blend), 2
        )
        gdi32.SelectObject(dc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)
        if not self.visible:
            self.visible = True
            self.raise_up()

    def move(self, x, y):
        user32.SetWindowPos(self.hwnd, _P(-1), int(x), int(y), 0, 0, 0x1 | 0x10)

    def raise_up(self):
        user32.SetWindowPos(self.hwnd, _P(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)

    def hide(self):
        if self.visible:
            self.visible = False
            user32.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, 0x1 | 0x2 | 0x4 | 0x10 | 0x80)


# ---------------------------------------------------------------- drawing


class Art:
    def __init__(self, scale):
        self.scale = scale

        def font(name, size, fallback):
            for file in (name, fallback):
                try:
                    return ImageFont.truetype(file, self.px(size))
                except OSError:
                    continue
            return ImageFont.load_default(self.px(size))

        self.title = font("seguisb.ttf", 15, "segoeuib.ttf")
        self.body = font("segoeui.ttf", 16, "arial.ttf")
        self.small = font("segoeui.ttf", 13, "arial.ttf")
        self.tag = font("seguisb.ttf", 13, "segoeuib.ttf")
        self.cursor = lru_cache(maxsize=8)(self._cursor)
        self.face = lru_cache(maxsize=64)(self._face)

    def px(self, n):
        return round(n * self.scale)

    def shape(self, size, paint):
        """Paint at four times the size and scale down, for smooth edges."""
        big = Image.new("RGBA", (size[0] * SMOOTH, size[1] * SMOOTH))
        paint(ImageDraw.Draw(big), self.scale * SMOOTH)
        return big.resize(size, Image.LANCZOS)

    def shadow(self, picture, blur, drop, strength):
        soft = Image.new("RGBA", picture.size, "#6B3F28")
        mask = Image.new("L", picture.size)
        mask.paste(picture.getchannel("A"), (0, self.px(drop)))
        soft.putalpha(mask.filter(ImageFilter.GaussianBlur(self.px(blur))).point(lambda v: int(v * strength)))
        return Image.alpha_composite(soft, picture)

    def _cursor(self, mode):
        """A plump arrow with a name tag. Its tip is at px(12), px(10)."""
        color = COLORS[mode]
        text = self.tag.getlength("Claude") / self.scale
        size = (self.px(48 + text + 24), self.px(82))

        def paint(d, s):
            tip = [(12, 10), (12, 37), (19, 31), (31, 29.5)]
            points = [(x * s, y * s) for x, y in tip]
            for fill, grow in (("white", 7.5), (color, 3)):  # thick round joints make the arrow plump
                shift = 2.6
                moved = [(x + shift * s, y + shift * s) for x, y in points]
                d.polygon(moved, fill=fill)
                d.line([*moved, moved[0], moved[1]], fill=fill, width=int(grow * s), joint="curve")
                for x, y in moved:
                    d.ellipse([x - grow * s / 2, y - grow * s / 2, x + grow * s / 2, y + grow * s / 2], fill=fill)
            box = [30 * s, 42 * s, (30 + text + 22) * s, 67 * s]
            d.rounded_rectangle(box, 12.5 * s, fill="white")
            d.rounded_rectangle([box[0] + 2 * s, box[1] + 2 * s, box[2] - 2 * s, box[3] - 2 * s], 10.5 * s, fill=color)

        picture = self.shape(size, paint)
        ImageDraw.Draw(picture).text((self.px(41 + text / 2), self.px(54)), "Claude", TEXT, self.tag, anchor="mm")
        return self.shadow(picture, 4, 3, 0.35)

    def _face(self, mode, look, blink):
        """look: -1, 0 or 1, where the eyes point. blink: eyes closed."""
        size = (self.px(52), self.px(52))

        def paint(d, s):
            s *= 52 / 44  # the numbers below are on a 44 grid

            def dot(x, y, r, fill, squash=1.0):
                d.ellipse([(x - r) * s, (y - r * squash) * s, (x + r) * s, (y + r * squash) * s], fill=fill)

            def curve(x, y, r, a, b, width=2.2):
                d.arc([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s], a, b, TEXT, int(width * s))

            # A soft flower for a head.
            for i in range(8):
                turn = math.tau * i / 8
                dot(22 + 12.5 * math.cos(turn), 22 + 12.5 * math.sin(turn), 7.4, COLORS[mode])
            dot(22, 22, 15, COLORS[mode])
            for x in (12.5, 31.5):
                dot(x, 25.5, 2.7, "#FFD2C2" if mode != "working" else "#FFC0A6", 0.72)
            if mode == "stopped":  # asleep
                for x in (16.5, 27.5):
                    curve(x, 19.5, 3, 15, 165)
                curve(22, 25.5, 2.2, 20, 160, 1.8)
                return
            for x in (16.5, 27.5):
                if blink:
                    curve(x, 22.5, 3, 200, 340)
                else:
                    dot(x + look * 1.1, 20.5, 2.9 if mode == "waiting" else 2.5, TEXT, 1.15)
                    dot(x + look * 1.1 + 0.9, 19.3, 0.9, "white")
            if mode == "waiting":
                dot(22, 28, 2, TEXT)
            else:
                curve(22, 24.2, 4, 25, 155, 2)

        return self.shape(size, paint)

    def wrap(self, text, limit, rows, font):
        out, row = [], ""
        for word in text.split():
            while font.getlength(word) > limit:  # a long address
                cut = len(word)
                while cut > 1 and font.getlength(word[:cut]) > limit:
                    cut -= 1
                if row:
                    out.append(row)
                    row = ""
                out.append(word[:cut])
                word = word[cut:]
            joined = f"{row} {word}".strip()
            if row and font.getlength(joined) > limit:
                out.append(row)
                row = word
            else:
                row = joined
        out.append(row)
        if len(out) > rows:
            out = out[:rows]
            while out[-1] and font.getlength(out[-1] + "…") > limit:
                out[-1] = out[-1][:-1]
            out[-1] = out[-1].rstrip() + "…"
        return out

    def card(self, mode, lines):
        """The card without its face. Returns the picture, the face's place and the dots' place."""
        margin, width = 26, 500
        inner = self.px(width - 80 - 24)
        lines = [t for t in lines if t.strip()]
        rows = []
        if lines:
            older = [] if mode in ROWS else lines[-3:-1]
            rows = [(self.wrap(t, inner, 1, self.small)[0], self.small, MUTED, 20) for t in older]
            rows += [(t, self.body, TEXT, 24) for t in self.wrap(lines[-1], inner, ROWS.get(mode, 2), self.body)]
        height = max(70, 42 + sum(r[3] for r in rows) + 14)
        size = (self.px(width + 2 * margin), self.px(height + 2 * margin))

        def paint(d, s):
            box = [margin * s, margin * s, (margin + width) * s, (margin + height) * s]
            d.rounded_rectangle(box, 24 * s, fill=EDGE)
            box = [box[0] + 1.5 * s, box[1] + 1.5 * s, box[2] - 1.5 * s, box[3] - 1.5 * s]
            d.rounded_rectangle(box, 22.5 * s, fill=CARD)
            if mode == "working":
                for i in range(2):
                    x = width + margin - 112 + 32 * i
                    d.rounded_rectangle([x * s, (margin + 14) * s, (x + 28) * s, (margin + 32) * s], 6 * s, fill=KEYCAP)

        picture = self.shadow(self.shape(size, paint), 9, 5, 0.32)
        d = ImageDraw.Draw(picture)
        left, y = margin + 80, margin + 23
        d.text((self.px(left), self.px(y)), TITLES[mode], TEXT, self.title, anchor="lm")
        right = margin + width - 22
        if mode == "working":
            for i in range(2):
                d.text((self.px(width + margin - 98 + 32 * i), self.px(y)), "Esc", MUTED, self.small, anchor="mm")
            d.text((self.px(right), self.px(y)), "dur", MUTED, self.small, anchor="rm")
        else:
            d.text((self.px(right), self.px(y)), HINTS[mode], MUTED, self.small, anchor="rm")
        y = margin + 42
        for text, font, fill, step in rows:
            d.text((self.px(left), self.px(y + step / 2)), text, fill, font, anchor="lm")
            y += step
        dots = (self.px(left) + int(self.title.getlength(TITLES[mode])) + self.px(10), self.px(margin + 25))
        return picture, (self.px(margin + 15), self.px(margin + 9)), dots

    def burst(self, mode, t):
        """A click: a ring that opens and six drops that fly out."""
        size = (self.px(110), self.px(110))
        fade = int(255 * (1 - t) ** 1.2)

        def paint(d, s):
            rgb = tuple(int(COLORS[mode][i : i + 2], 16) for i in (1, 3, 5))
            r = 9 + 22 * (1 - (1 - t) ** 3)
            box = [(55 - r) * s, (55 - r) * s, (55 + r) * s, (55 + r) * s]
            d.ellipse(box, outline=(*rgb, fade), width=max(1, int((5 * (1 - t) + 1) * s)))
            for i in range(6):
                turn = math.tau * (i + 0.5) / 6
                far, drop = r + 9 + 6 * t, 2.8 * (1 - t * 0.7)
                x, y = 55 + far * math.cos(turn), 55 + far * math.sin(turn)
                d.ellipse([(x - drop) * s, (y - drop) * s, (x + drop) * s, (y + drop) * s], fill=(*rgb, fade))

        return self.shape(size, paint)


# ---------------------------------------------------------------- behaviour


class Overlay:
    def __init__(self):
        self.art = Art(user32.GetDpiForSystem() / 96)
        self.panel, self.arrow, self.ring = Layer(), Layer(), Layer()
        self.mode, self.lines = "working", deque(maxlen=4)
        self.pos = self.motion = self.click = self.card = None
        self.seen = self.stay = self.opened = self.closing = 0.0
        self.shown = False
        self.last = None
        self.alpha = 0.0

    def put_arrow(self):
        x, y = self.pos[0] - self.art.px(12), self.pos[1] - self.art.px(10)
        if self.arrow.visible and self.arrow_mode == self.mode:
            self.arrow.move(x, y)
        else:
            self.arrow_mode = self.mode
            self.arrow.show(self.art.cursor(self.mode), x, y)

    def handle(self, event):
        op, now = event.get("op"), time.monotonic()
        if op == "hide":
            self.seen = self.stay = 0.0
            return
        if op == "state" and event.get("state") in COLORS:
            if "message" in (event["state"], self.mode):  # a message stands alone
                self.lines.clear()
            self.mode = event["state"]
        self.stay = 0.0
        if event.get("text"):
            self.lines.append(str(event["text"])[:700])
            self.stay = len(self.lines[-1]) * 0.12
        if op in ("move", "click"):
            target = (int(event["x"]), int(event["y"]))
            if self.pos is None:
                self.pos = win32gui.GetCursorPos()
            if op == "move":
                self.motion = (now, max(0.01, event.get("ms", 450) / 1000), self.pos, target)
            else:
                self.motion, self.pos = None, target
                self.click = (now, target)
        self.seen = now
        if not self.shown:
            self.shown, self.opened = True, now
        self.closing = 0.0
        self.card = self.art.card(self.mode, list(self.lines))
        self.last = None
        self.place()
        for layer in (self.panel, self.arrow):
            if layer.visible:
                layer.raise_up()
        if self.pos:
            self.put_arrow()

    def place(self):
        x, y = (self.motion[3] if self.motion else self.pos) or win32gui.GetCursorPos()
        area = work_area(x, y)
        width, height = self.card[0].size
        middle, px = (area.left + area.right) // 2, self.art.px
        top = area.bottom - height + px(10)
        if y > top - px(70) and abs(x - middle) < width // 2 + px(70):  # do not cover the place being used
            top = area.top - px(12)
        self.spot = (middle - width // 2, top)

    def draw_panel(self, now):
        """The card slides in, the eyes blink and look around, three dots hop while working."""
        if self.closing:
            alpha = max(0.0, 1 - (now - self.closing) / 0.22)
            if alpha <= 0:
                self.shown, self.closing, self.pos = False, 0.0, None
                self.lines.clear()
                self.panel.hide()
                self.arrow.hide()
                return
        else:
            alpha = min(1.0, (now - self.opened) / 0.24)
        ease = 1 - (1 - alpha) ** 3
        beat = now % 3.8
        blink = beat < 0.13
        look = 0
        if self.mode == "working" and self.motion:
            look = 1 if self.motion[3][0] > self.motion[2][0] else -1
        busy = self.mode == "working" and now - self.seen < 6
        hop = int(now * 20) if busy else -1
        key = (blink, look, hop, round(ease, 2))
        if key == self.last:
            return
        self.last = key
        base, face, dots = self.card
        picture = base.copy()
        picture.alpha_composite(self.art.face(self.mode, look, blink), face)
        if busy:
            px = self.art.px

            def paint(d, s):
                for i in range(3):
                    up = max(0.0, math.sin(now * 7 - i * 0.8)) * 4
                    d.ellipse([(2 + 8 * i) * s, (7 - up) * s, (6.4 + 8 * i) * s, (11.4 - up) * s], fill=COLORS["working"])

            picture.alpha_composite(self.art.shape((px(26), px(14)), paint), (dots[0], dots[1] - px(8)))
        self.panel.show(picture, self.spot[0], self.spot[1] + self.art.px(16) * (1 - ease), ease)

    def tick(self):
        now = time.monotonic()
        if self.motion:
            start, length, a, b = self.motion
            t = min(1.0, (now - start) / length)
            ease = t * t * (3 - 2 * t)
            self.pos = (a[0] + (b[0] - a[0]) * ease, a[1] + (b[1] - a[1]) * ease)
            self.put_arrow()
            if t >= 1:
                self.motion = None
        if self.click:
            start, (x, y) = self.click
            t = (now - start) / 0.6
            if t >= 1:
                self.click = None
                self.ring.hide()
            else:
                self.ring.show(self.art.burst(self.mode, t), x - self.art.px(55), y - self.art.px(55))
        if self.shown:
            if not self.closing and now - self.seen > max(HIDE_AFTER[self.mode], self.stay):
                self.closing = now
            self.draw_panel(now)
        return bool(self.motion or self.click or self.shown and (self.closing or now - self.opened < 0.3))


def main():
    ensure_dpi_aware()
    inbox = queue.Queue()

    def read():
        for line in sys.stdin:
            try:
                inbox.put(json.loads(line))
            except ValueError:
                continue
        inbox.put({"op": "quit"})

    threading.Thread(target=read, daemon=True).start()
    overlay = Overlay()
    while True:
        try:
            while True:
                event = inbox.get_nowait()
                if event.get("op") == "quit":
                    return
                overlay.handle(event)
        except queue.Empty:
            pass
        win32gui.PumpWaitingMessages()
        time.sleep(0.008 if overlay.tick() else 0.025)


if __name__ == "__main__":
    main()
