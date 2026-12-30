"""The separate cursor, checked in a temporary Edge window that is closed again.

    .venv\\Scripts\\python.exe -I -X utf8 -B tests\\web_check.py

Half of it runs while another window covers Edge completely. Every move of the user's mouse pointer by the server is
recorded, so you can go on using the mouse. Takes about 50 seconds.
"""

import asyncio
import faulthandler
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("server", HERE.parent / "server.py")
s = importlib.util.module_from_spec(spec)
sys.modules["server"] = s
spec.loader.exec_module(s)
g = s.win32gui
failed, moves, returned = [], [], []
real_move = s.win32api.SetCursorPos


def recorded(point):
    moves.append(tuple(point))
    real_move(point)


s.win32api.SetCursorPos = recorded


def ok(name, passed, seen=""):
    print(("ok    " if passed else "FAIL  ") + name + ("" if passed else f"  -> {seen}"), flush=True)
    if not passed:
        failed.append(name)


def find(text):
    return next((t.hwnd for t, title in s.windows() if text in title), 0)


def cover(box):
    """A window of a program that has nothing to do with Edge."""
    g.CreateWindow("Static", "ffcover", 0x10CF0000, *box, 0, 0, 0, None)
    g.PumpMessages()


async def main():
    s.ensure_dpi_aware()
    edge = next(
        (p for v in ("ProgramFiles(x86)", "ProgramFiles") if (p := Path(os.environ[v]) / "Microsoft/Edge/Application/msedge.exe").is_file()),
        None,
    )
    if not edge:
        print("Edge not found, skipped")
        return False
    profile = tempfile.mkdtemp(prefix="ffcheck-")
    browser = subprocess.Popen(
        [str(edge), f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--window-size=760,640",
         "--window-position=220,220", "--new-window", (HERE / "page.html").as_uri()],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    live = s.Live()
    await live.start()
    stay = live.stay_behind

    async def stay_behind(target, front):
        if s.hd.foreground() == target and front != target.hwnd:
            returned.append(g.GetWindowText(front)[:20])
        await stay(target, front)

    live.stay_behind = stay_behind
    hwnd, top = 0, None
    try:
        await live.until(lambda: find("ffcheck"), 15)
        hwnd = find("ffcheck")
        await asyncio.sleep(1.5)

        def state():
            return {k: float(v) for k, v in re.findall(r"\b([a-z])([\d.]+)", g.GetWindowText(hwnd).split(" - ")[0])}

        async def number(name):
            for _ in range(8):
                await live.look(hwnd)
                for i, e in enumerate(live.view.elements, 1):
                    if e["name"] == name:
                        return i
                await asyncio.sleep(0.4)
            raise SystemExit(f"{name} not listed: {[e['name'] for e in live.view.elements]}")

        async def at(x, y):
            """Page position to picture position, by the known places of two elements."""
            await number("Press")
            by = {e["name"]: e for e in live.view.elements}
            one, two = by["Press"], by["Area"]  # centres 80,40 and 330,120
            kx, ky = (two["x"] - one["x"]) / 250, (two["y"] - one["y"]) / 80
            return round(one["x"] + (x - 80) * kx), round(one["y"] + (y - 40) * ky)

        async def do(lines, background=False):
            live.notes = []
            for _ in range(3):
                moves.clear()
                returned.clear()
                epoch = live.io.epoch()
                done = await live.act(lines, "test", background or None)
                live.give_back()
                if "Kullanıcı" not in str(done.get("stopped_at", "")):
                    break
                print("      (mouse or keyboard in use, trying again)", flush=True)
                await live.look(hwnd)
            await asyncio.sleep(1.2 if background else 0.3)  # a covered page runs its timers once a second
            done["moves"], done["came_forward"] = list(moves), list(returned)
            done["you"] = live.io.epoch() != epoch
            done["front"] = g.GetWindowText(g.GetForegroundWindow())[:30]
            return done

        for behind in (False, True):
            word = "covered" if behind else "in front"
            if behind:
                box = g.GetWindowRect(hwnd)
                size = (box[0] - 60, box[1] - 60, box[2] - box[0] + 120, box[3] - box[1] + 120)
                top = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "-B", __file__, "cover", *map(str, size)])
                await live.until(lambda: g.FindWindow(None, "ffcover"))
                s.send_keys([135])
                g.SetForegroundWindow(g.FindWindow(None, "ffcover"))
                await asyncio.sleep(0.5)
                ok("Edge is covered", g.GetForegroundWindow() == g.FindWindow(None, "ffcover"))

            async def test(name, lines, good):
                was = state()
                done = await do(lines, behind)
                await live.until(lambda: good(was, state()), 4)  # a busy PC takes longer
                now = state()
                ok(f"{word}: {name}", good(was, now) and not done.get("stopped_at"), (done, now))
                if done["came_forward"]:
                    print(f"      (Edge came forward by itself and was put back behind {done['came_forward']})")
                ok(f"{word}: {name}, without the user's pointer", not done["moves"], done)
                if behind:
                    if done["you"]:
                        print("      (you were clicking or typing, not judged: still behind)")
                    else:
                        ok(f"{word}: {name}, still behind", not done["front"].startswith("ffcheck"), done)

            await test("click", [f'click #{await number("Press")}'], lambda a, b: b["c"] == a["c"] + 1)
            await test("right click", [f'click #{await number("Press")} right'], lambda a, b: b["r"] == a["r"] + 1)
            await test("triple click", [f'triple click #{await number("Press")}'], lambda a, b: b["t"] == a["t"] + 1)
            await test("typing", [f'type #{await number("Field")} "şu ğüzel 🙂"'], lambda a, b: b["i"] == a["i"] + 11)
            x, y = await at(500, 450)
            await test("scrolling down", [f"scroll {x} {y} 0 480"], lambda a, b: b["y"] > a["y"] + 200)
            await live.look(hwnd)
            await test("scrolling up", [f"scroll {x} {y} 0 -480"], lambda a, b: b["y"] < a["y"] - 200)
            (x, y), (x2, y2) = await at(40, 220), await at(300, 220)
            await live.look(hwnd)
            if not behind:
                done = await do([f"drag {x} {y} {x2} {y2}"])
                ok("in front: dragging", abs(state()["d"] - 300) < 8, (done, state()))
                ok("in front: dragging, without the user's pointer", not done["moves"], done["moves"][:3])
                x, y = await at(100, 340)
                await test("scrolling sideways", [f"scroll {x} {y} 360 0"], lambda a, b: b["x"] > a["x"] + 100)
                await live.look(hwnd)
                done = await do([f'type #{await number("Area")} "bir\\niki\\nüç"'])
                ok("in front: several lines", "a3.10" in g.GetWindowText(hwnd), (done, g.GetWindowText(hwnd)))
                await number("Field")
                done = await do([f'type #{await number("Field")} "a\\nb"'])
                ok("a line break in a one-line field asks", "needs_user_yes" in done and state()["e"] == 0, done)
                x, y = await at(500, 450)
                for _ in range(4):  # smooth scrolling needs a moment to arrive
                    await live.look(hwnd)
                    done = await do([f"scroll {x} {y} 0 6000"])
                    if live.notes:
                        break
                if "Kullanıcı" in str(done.get("stopped_at", "")):
                    print("      (you were clicking or typing, not judged: the end of the page)")
                else:
                    ok("the end of the page is noticed", any("sonu" in n for n in live.notes), (live.notes, done))
                await live.look(hwnd)
                await do([f"scroll {x} {y} 0 -6000"])
            else:
                await test("dragging", [f"drag {x} {y} {x2} {y2}"], lambda a, b: abs(b["d"] - 300) < 8)
                await do([f'click #{await number("Field")}'], True)
                await live.look(hwnd)
                done = await do(["press return"], True)
                ok("covered: Return in a form asks", "needs_user_yes" in done and state()["e"] == 0, done)
            done = await do([f'click #{await number("Delete all")}'], behind)
            ok(f"{word}: a risky button asks", "needs_user_yes" in done, done)
            await live.look(hwnd)
    finally:
        if hwnd and g.IsWindow(hwnd):
            g.PostMessage(hwnd, 0x10, 0, 0)
            await live.until(lambda: not g.IsWindow(hwnd), 5)
        if top and (window := g.FindWindow(None, "ffcover")):
            g.PostMessage(window, 0x12, 0, 0)  # WM_QUIT ends its message loop
        await asyncio.sleep(1)
        if browser.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(browser.pid)], capture_output=True)
            await asyncio.sleep(0.5)
        shutil.rmtree(profile, ignore_errors=True)
        await live.close()
    print(f"\n{len(failed)} failed" if failed else "\nall passed")
    return bool(failed)


if __name__ == "__main__":
    if "cover" in sys.argv[1:]:
        s.ensure_dpi_aware()
        cover([int(n) for n in sys.argv[2:6]])
        os._exit(0)
    faulthandler.dump_traceback_later(100, exit=True)
    code = 1
    try:
        code = asyncio.run(main())
    except BaseException:
        import traceback

        traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
