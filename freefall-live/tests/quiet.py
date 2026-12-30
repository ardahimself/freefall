"""Wait until nobody has touched mouse or keyboard for a while, so that a check does not get in anyone's way."""

import ctypes
import sys
import time


def idle() -> float:
    info = (ctypes.c_uint32 * 2)(8, 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info[1] & 0xFFFFFFFF) / 1000


if __name__ == "__main__":
    want, give_up = float(sys.argv[1]), time.monotonic() + float(sys.argv[2])
    while idle() < want:
        if time.monotonic() > give_up:
            sys.exit("somebody is using this PC")
        time.sleep(0.5)
