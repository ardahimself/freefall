"""End-to-end check on this PC. Opens its own small window and sends real input only to it.

    .venv\\Scripts\\python.exe -I -X utf8 -B tests\\live_check.py

Takes under a minute. Leave the mouse and keyboard alone meanwhile, or steps are refused on purpose.
"""

import asyncio
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIN, CLOSE, ASK = 11, 12, 13
HANG, DIALOG, HITS = 0x8001, 0x8002, 0x8003


def fixture():
    """A window that draws its own frame, like a browser: Windows then reports a ghost title bar."""
    import win32api
    import win32con as wc
    import win32gui as g

    state = {"ask": False, "hits": 0}

    def hit(*_):
        state["hits"] += 1
        return 0

    def command(hwnd, _msg, w, _l):
        if w & 0xFFFF == MIN:
            g.ShowWindow(hwnd, 6)
        elif w & 0xFFFF == CLOSE:
            g.PostMessage(hwnd, 0x10, 0, 0)
        return 0

    def dialog(hwnd, *_):
        state["ask"] = True
        g.MessageBox(hwnd, "Fixture question", "Fixture dialog", 0)
        state["ask"] = False
        return 0

    cls = g.WNDCLASS()
    cls.hInstance = win32api.GetModuleHandle(None)
    cls.lpszClassName = "FreefallLiveFixture"
    cls.hbrBackground = 6
    cls.lpfnWndProc = {
        wc.WM_DESTROY: lambda *_: g.PostQuitMessage(0) or 0,
        0x83: lambda h, m, w, l: 0,  # WM_NCCALCSIZE: the client area covers the title bar
        wc.WM_COMMAND: command,
        HANG: lambda h, m, w, l: time.sleep(w) or 0,
        DIALOG: dialog,
        0x201: hit,  # a click on the bare window, like on a 3D view: only a real pointer gets there
        HITS: lambda *_: state["hits"],
    }
    atom = g.RegisterClass(cls)
    hwnd = g.CreateWindow(atom, "Freefall live fixture", wc.WS_OVERLAPPEDWINDOW, 300, 240, 700, 320, 0, 0, cls.hInstance, None)
    child = wc.WS_CHILD | wc.WS_VISIBLE
    edit = g.CreateWindow("EDIT", "", child | wc.WS_BORDER, 40, 100, 500, 30, hwnd, 10, cls.hInstance, None)
    notes = g.CreateWindow("EDIT", "", child | wc.WS_BORDER | wc.WS_VSCROLL | 4, 340, 150, 300, 80, hwnd, 14, cls.hInstance, None)
    g.SetWindowText(notes, "\r\n".join(f"line {i}" for i in range(80)))
    g.CreateWindow("BUTTON", "Shrink", child, 40, 160, 120, 40, hwnd, MIN, cls.hInstance, None)
    g.CreateWindow("BUTTON", "Leave", child, 200, 160, 120, 40, hwnd, CLOSE, cls.hInstance, None)
    g.ShowWindow(hwnd, 5)
    print(hwnd, edit, notes, flush=True)
    g.PumpMessages()


def load():
    spec = importlib.util.spec_from_file_location("server", HERE.parent / "server.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["server"] = module
    spec.loader.exec_module(module)
    return module


async def main():
    s = load()
    import win32gui as g

    s.ensure_dpi_aware()
    failed, moves, real_move = [], [], s.win32api.SetCursorPos

    def recorded(point):
        moves.append(tuple(point))
        real_move(point)

    s.win32api.SetCursorPos = recorded

    def ok(name, passed, seen=""):
        print(("ok    " if passed else "FAIL  ") + name + ("" if passed else f"  -> {seen}"), flush=True)
        if not passed:
            failed.append(name)

    async def refusal(work):
        try:
            return f"no refusal: {await work}"
        except s.Refusal as exc:
            return str(exc)

    def number(name):
        return next((i for i, e in enumerate(live.view.elements, 1) if name in (e["name"], e["role"])), 0)

    child = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "-B", __file__, "fixture"], stdout=subprocess.PIPE)
    live = s.Live()
    await live.start()
    try:
        hwnd, edit, notes = map(int, child.stdout.readline().split())
        await asyncio.sleep(0.5)
        home = g.GetWindowRect(hwnd)
        target = s.hd.window_target(hwnd)

        # Ghost title bar (Firefox: 'click #4' hit nothing called Close)
        info, _ = await live.look(hwnd)
        names = [e["name"] for e in live.view.elements]
        ghosts = await live.ax.run(live.ax._ghosts, target)
        ok("ghost title bar is recognised", any(n[0] for n in ghosts), ghosts)
        ok("ghost buttons are not listed", "Shrink" in names and not {n[0] for n in ghosts if n[0]} & set(names), names)

        for _ in range(3):  # someone at the mouse makes this refuse, which is right but not what is tested
            done = await live.act([f'type #{number("field")} "merhaba dünya"'], "fixture: typing")
            if "Kullanıcı" not in done.get("stopped_at", {}).get("reason", ""):
                break
            print("      (mouse or keyboard in use, trying again)", flush=True)
            await live.look(hwnd)
        size = g.SendMessage(edit, 0xE, 0, 0)
        ok("typing reaches the field", size == 13 and not done.get("stopped_at"), (size, done))

        # The user's pointer stays theirs
        info, _ = await live.look(hwnd)
        view = live.view.frame

        def spot(x, y):
            return f'{x * view.width // view.meta["box"][2]} {y * view.height // view.meta["box"][3]}'

        top = lambda: g.SendMessage(notes, 0xCE, 0, 0)  # first visible line
        for amount, good in ((480, lambda a, b: b > a), (-480, lambda a, b: b < a)):
            was = top()
            done = await live.act([f"scroll {spot(480, 190)} 0 {amount}"], "fixture: scrolling")
            ok(f"scrolling by {amount}", good(was, top()), (was, top(), done))
            await live.look(hwnd)
        await live.act([f"triple click {spot(400, 160)}"], "fixture: selecting")
        ok("no step so far touched the pointer", not moves, moves)
        await live.look(hwnd)
        live.hand, s.HAND_WAIT = time.monotonic() + 1, 0.2
        done = await live.act([f"click {spot(620, 270)}"], "fixture: bare window")
        why = str(done.get("stopped_at", ""))
        ok("a pointer in use is not taken", "şu an onları kullanıyor" in why and not moves, (done, moves))
        await live.look(hwnd)
        live.hand, s.HAND_WAIT, hits = 0.0, 12.0, g.SendMessage(hwnd, HITS, 0, 0)
        done = await live.act([f"click {spot(620, 270)}"], "fixture: bare window")
        if done["done"]:
            ok("a free pointer is borrowed", g.SendMessage(hwnd, HITS, 0, 0) == hits + 1, done)
            ok("and given back", len(moves) >= 2 and not live.home, moves)
        else:
            print("      (you were using the mouse, not judged: borrowing it)")
        moves.clear()

        # A step that minimizes the window, then wait
        await live.look(hwnd)
        await live.look(hwnd)
        done = await live.act([f'click #{number("Shrink")}', "wait 300"], "fixture: shrink")
        ok("wait runs after the window went away", len(done["done"]) == 2 and g.IsIconic(hwnd), done)
        shown = [w for w in s.listing() if w["id"] == hwnd]
        ok("minimized windows are marked", bool(shown and shown[0].get("minimized")), shown)
        try:
            info, _ = await live.look()
            ok("look falls back to a visible window", info["window"]["id"] != hwnd, info["window"])
        except s.Refusal as exc:
            # Nothing else is open, or the app that came to the front is busy. Never this minimized window.
            ok("look says why there is no picture", str(exc) == s.HUNG or "hepsi simge" in str(exc), exc)

        # Window tool and Windows keys
        await live.window("restore", hwnd)
        ok("restore", not g.IsIconic(hwnd) and s.hd.foreground() == target)
        await live.look(hwnd)
        await live.act(["press win+up"], "fixture: maximize")
        ok("win+up maximizes", g.GetWindowPlacement(hwnd)[1] == 3)
        for n in range(len(s.monitors()), 0, -1):
            await live.window("move", hwnd, n)
            ok(f"move to monitor {n}, still maximized", s.monitor_of(hwnd) == n and g.GetWindowPlacement(hwnd)[1] == 3)
        for side in ("left", "right"):
            await live.window(side, hwnd, 1)
            left, _, right, _ = g.GetWindowRect(hwnd)
            work = s.monitors()[0][1]["Work"]
            middle = (work[0] + work[2]) // 2
            want = (work[0], middle) if side == "left" else (middle, work[2])
            ok(f"{side} half of the screen", (left, right) == want, ((left, right), want))
        keys, real_keys = [], s.send_keys
        s.send_keys = lambda codes: keys.extend(codes) or True
        await live.media("play_pause")
        await live.media("volume", 30)
        s.send_keys = real_keys
        ok("media keys", keys == [179] + [174] * 50 + [175] * 15, keys[:5])
        calls, real = [], s.hd.show_desktop
        s.hd.show_desktop = lambda: calls.append(1)
        await live.look(hwnd)
        real_list, s.windows = s.windows, lambda: []  # or it would minimize everything that is open here
        await live.act(["press windows+d", "wait 100"], "fixture: desktop")
        s.windows = real_list
        s.hd.show_desktop = real
        ok("windows+d shows the desktop", calls == [1], calls)
        ok("other Windows keys are refused", "window" in await refusal(live.act(["press win+r"], "fixture")))

        # Partly off the screen (Studio: target x=3879 on a 3440 wide screen)
        last = s.monitors()[-1 if len(s.monitors()) == 1 else 0][1]["Monitor"]
        g.SetWindowPos(hwnd, 0, last[2] - 200, last[3] - 250, home[2] - home[0], home[3] - home[1], 0x14)
        info, _ = await live.look(hwnd)
        ok("off-screen part is reported", "dışında" in info.get("note", ""), info.get("note"))
        ok("off-screen buttons are not listed", not number("Leave"), info["elements"])
        done = await live.act([f"click {info['image'][0] - 20} {info['image'][1] - 20}"], "fixture: off-screen")
        ok("off-screen click explains itself", "maximize" in done["stopped_at"]["reason"], done)
        g.SetWindowPos(hwnd, 0, home[0], home[1], home[2] - home[0], home[3] - home[1], 0x14)

        # An app that is loading
        g.PostMessage(hwnd, HANG, 8, 0)
        await asyncio.sleep(5.6)  # Windows calls a window hung after 5 s without messages
        began = time.monotonic()
        info, _ = await live.look(hwnd)
        ok("look waits for a loading app", 0.3 < time.monotonic() - began < 6, time.monotonic() - began)
        g.PostMessage(hwnd, HANG, 14, 0)
        await asyncio.sleep(5.6)
        g.IsWindow(hwnd)
        s.HUNG_WAIT = 1.0
        ok("a hung app is named as such", "yanıt vermiyor" in await refusal(live.look(hwnd)))
        done = await live.act(["wait 500"], "fixture: loading")
        ok("waiting needs no window in front", done["done"] == ["wait 500"], done)
        s.HUNG_WAIT = 12.0
        await live.look(hwnd)

        # A dialog in front
        g.PostMessage(hwnd, DIALOG, 0, 0)
        await asyncio.sleep(0.6)
        box = s.modal(target)
        ok("the blocking dialog is found", bool(box), box)
        done = await live.act(["press tab"], "fixture: dialog")
        ok("act points at the dialog", bool(box) and done.get("window") == box.hwnd, done)
        ok("close asks for the dialog first", "iletişim" in await refusal(live.window("close", hwnd)))
        info, _ = await live.look()
        await live.act(["press escape"], "fixture: dialog")
        await asyncio.sleep(0.4)
        ok("the dialog can be answered", s.modal(target) is None)

        done = await live.window("close", hwnd)
        ok("close closes", done.get("closed") is True and not g.IsWindow(hwnd), done)
        ok("the pointer was left alone all along", not moves, moves)
    finally:
        if child.poll() is None:
            child.kill()
        await live.close()
    print(f"\n{len(failed)} failed" if failed else "\nall passed")
    return bool(failed)


if __name__ == "__main__":
    if "fixture" in sys.argv[1:]:
        import ctypes

        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        fixture()
    else:
        code = asyncio.run(main())
        sys.stdout.flush()
        os._exit(code)
