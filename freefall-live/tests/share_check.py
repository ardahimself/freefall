"""You type, Claude works: both at once, in windows this check opens itself.

    .venv\\Scripts\\python.exe -I -X utf8 -B tests\\share_check.py

A stand-in for you types letters into the check's own window, and stops at once when another window is in front. Takes
about 40 seconds. Using the PC meanwhile is fine, but what you disturb is then not judged.
"""

import asyncio
import faulthandler
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from live_check import load  # noqa: E402

LETTERS = "the quick brown fox jumps over the lazy dog "


def desk(left, top):
    """Two fields in one window, in front of everything the check does behind it."""
    import win32api
    import win32con as wc
    import win32gui as g

    cls = g.WNDCLASS()
    cls.hInstance = win32api.GetModuleHandle(None)
    cls.lpszClassName, cls.hbrBackground = "FreefallShareDesk", 6
    edits = []
    cls.lpfnWndProc = {wc.WM_DESTROY: lambda *_: g.PostQuitMessage(0) or 0, 7: lambda *_: edits and g.SetFocus(edits[0]) and 0 or 0}
    atom = g.RegisterClass(cls)
    hwnd = g.CreateWindow(atom, "Freefall share check", wc.WS_OVERLAPPEDWINDOW, left, top, 1100, 900, 0, 0, cls.hInstance, None)
    child = wc.WS_CHILD | wc.WS_VISIBLE | wc.WS_BORDER
    edits += [g.CreateWindow("EDIT", "", child | 4, 30, 40 + 130 * i, 900, 90, hwnd, 10 + i, cls.hInstance, None) for i in (0, 1)]
    g.ShowWindow(hwnd, 5)
    g.SetFocus(edits[0])
    print(hwnd, *edits, flush=True)
    g.PumpMessages()


async def main():
    s = load()
    g = s.win32gui
    s.ensure_dpi_aware()
    failed, moves, real_move = [], [], s.win32api.SetCursorPos
    s.win32api.SetCursorPos = lambda p: (moves.append(p), real_move(p))

    def ok(name, passed, seen=""):
        print(("ok    " if passed else "FAIL  ") + name + ("" if passed else f"  -> {seen}"), flush=True)
        if not passed:
            failed.append(name)

    page, strays, skipped = 0, [], []

    def you(hwnd, text, out):
        """Untagged keys, which the server takes for the user's own."""
        done = ""
        for letter in text:
            if s.in_front() == page and page != hwnd:  # caught in a blink: this letter would have gone astray
                strays.append(letter)
                live_wait = time.monotonic() + 0.3
                while s.in_front() == page and time.monotonic() < live_wait:
                    time.sleep(0.005)
            if (other := s.in_front()) != hwnd:
                print("      another window came in front" + (": the page" if other == page else ""))
                break
            batch = (s.Input * 2)()
            for item, flags in zip(batch, (4, 6)):
                item.type = 1
                item.body.key = s.KeyInput(0, ord(letter), flags, 0, 0)
            s._send(batch)
            done += letter
            time.sleep(0.07)
        out.append(done)

    def text_of(edit):
        size = g.SendMessage(edit, 0xE, 0, 0) + 1
        buffer = s.ct.create_unicode_buffer(size)
        s.user32.SendMessageW(edit, 0xD, size, buffer)
        return buffer.value

    async def together(front, letters, work):
        """You in one place, Claude in another."""
        out = []
        writer = threading.Thread(target=you, args=(front, letters, out))
        writer.start()
        await asyncio.sleep(0.5)
        result = await work()
        await asyncio.to_thread(writer.join)
        await asyncio.sleep(0.4)
        return out[0], result

    async def forward(hwnd):
        s.send_keys([135])
        try:
            g.SetForegroundWindow(hwnd)
        except g.error:
            pass
        return await live.until(lambda: g.GetForegroundWindow() == hwnd, 1)

    async def number(hwnd, name, nth=0):
        for _ in range(8):
            await live.look(hwnd)
            found = [i for i, e in enumerate(live.view.elements, 1) if name in (e["name"], e["role"])]
            if len(found) > nth:
                return found[nth]
            await asyncio.sleep(0.3)
        raise SystemExit(f"{name} not listed: {live.view.elements}")

    edge = next(p for v in ("ProgramFiles(x86)", "ProgramFiles") if (p := Path(os.environ[v]) / "Microsoft/Edge/Application/msedge.exe").is_file())
    profile = tempfile.mkdtemp(prefix="ffcheck-")
    browser = subprocess.Popen(
        [str(edge), f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--window-size=760,640",
         "--window-position=260,260", "--new-window", (HERE / "page.html").as_uri()],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    live, child = s.Live(), None
    await live.start()
    find = lambda: next((t.hwnd for t, title in s.windows() if "ffcheck" in title), 0)
    try:
        await live.until(find, 15)
        page = find()
        await asyncio.sleep(1)
        await number(page, "Press")
        child = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "-B", __file__, "desk", "200", "200"], stdout=subprocess.PIPE)
        front, one, two = map(int, child.stdout.readline().split())
        await asyncio.sleep(0.5)

        def state():
            return g.GetWindowText(page).split(" - ")[0]

        def judge(name, typed, wanted, passed, seen):
            if len(typed) < wanted:
                skipped.append(name)
                print(f"      (another window came in front, not judged: {name})")
            else:
                ok(name, passed, seen)

        # 1. You in your window, Claude in a page behind it
        await forward(front)
        field, area, press = await number(page, "Field"), await number(page, "Area"), await number(page, "Press")
        was, blinks, letters = state(), [], LETTERS * 3

        async def behind():
            watch = asyncio.create_task(watcher())
            done = [await live.act([f"click #{press}", f'type #{field} "claude burada ğüş"', f'type #{area} "bir\\niki"'], "share")]
            await live.look(page)
            box = live.view.frame
            done.append(await live.act([f"scroll {box.width - 60} {box.height - 60} 0 480"], "share"))
            watch.cancel()
            return done

        async def watcher():
            gone = 0.0  # for how long at a time the page was in front of you
            while True:
                if g.GetForegroundWindow() == page:
                    gone = gone or time.monotonic()
                elif gone:
                    blinks.append(round(time.monotonic() - gone, 3))
                    gone = 0.0
                await asyncio.sleep(0.005)

        typed, done = await together(front, letters, behind)
        now = state()
        judge("your text is whole while Claude works behind", typed, len(letters), text_of(one) == letters, text_of(one))
        judge("Claude's click, two texts and scroll arrived", typed, len(letters),
              "c1 " in now and "i17" in now and "a2.7" in now and "y0" not in now, (was, now, done))  # fmt: skip
        judge("at most one of your letters could have strayed", typed, len(letters), len(strays) <= 1, strays)
        judge("your window stayed in front (a blink under 0.15 s for several lines)", typed, len(letters),
              len(blinks) <= 3 and max(blinks, default=0) < 0.15, blinks)  # fmt: skip
        print(f"      page in front for: {blinks or 'never'}")

        # 2. Two fields of one window
        await forward(front)
        s.user32.SendMessageW(one, 0xC, 0, s.ct.c_wchar_p(""))
        nth = await number(front, "field", 1)
        typed, done = await together(front, LETTERS, lambda: live.act([f'type #{nth} "claude yazıyor, sen de"'], "share"))
        judge("same window: your field is whole", typed, len(LETTERS), text_of(one) == LETTERS, text_of(one))
        judge("same window: Claude's field is whole", typed, len(LETTERS), text_of(two) == "claude yazıyor, sen de", (text_of(two), done))

        # 3. One field: Claude waits for you to finish
        nth = await number(front, "field", 0)
        s.user32.SendMessageW(one, 0xC, 0, s.ct.c_wchar_p(""))
        typed, done = await together(front, LETTERS[:20], lambda: live.act([f'type #{nth} "CLAUDE"'], "share"))
        got = text_of(one)
        judge("same field: Claude waits, nothing is mixed", typed, 20, got == LETTERS[:20] + "CLAUDE", (got, done))

        # 4. Two fields of one page
        await forward(page)
        field, area = await number(page, "Field"), await number(page, "Area")
        live.hand = 0.0
        print("     ", (await live.act([f"click #{field}"], "share"))["done"])
        await live.look(page)
        before = int(re.search(r"i(\d+)", state())[1])
        typed, done = await together(page, LETTERS, lambda: live.act([f'type #{area} "\\nuc dort bes"'], "share"))
        now = state()
        mine, yours = int(re.search(r"a\d+\.(\d+)", now)[1]) - 19, int(re.search(r"i(\d+)", now)[1]) - before
        judge("same page: Claude's field arrived", typed, len(LETTERS), 0 <= mine <= 1, (mine, now, done))
        judge("same page: at most one of your letters strayed", typed, len(LETTERS), len(LETTERS) - 1 <= yours <= len(LETTERS), (yours, now, live.notes))
        ok("your pointer was never touched", not moves, moves)
    finally:
        if child:
            child.kill()
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(child.pid)], capture_output=True)
        if page and g.IsWindow(page):
            g.PostMessage(page, 0x10, 0, 0)
            await live.until(lambda: not g.IsWindow(page), 4)
        await asyncio.sleep(1)
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(browser.pid)], capture_output=True)
        shutil.rmtree(profile, ignore_errors=True)
        await live.close()
    print(f"\n{len(failed)} failed" if failed else "\nnothing failed", f"{len(skipped)} not judged", sep=", ")
    return bool(failed)


if __name__ == "__main__":
    if "desk" in sys.argv[1:]:
        import ctypes

        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        desk(int(sys.argv[2]), int(sys.argv[3]))
        os._exit(0)
    faulthandler.dump_traceback_later(90, exit=True)
    code = 1
    try:
        code = asyncio.run(main())
    except BaseException:
        import traceback

        traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
