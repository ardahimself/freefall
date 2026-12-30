# freefall-live

Freefall, optimized for Windows use. Built on Freefall v0.5.0.

Tell Claude what you want done on your PC, by voice or in writing, and watch it happen: it opens apps, clicks, drags,
types, scrolls and manages windows. No hands needed.

It has its own cursor. Your mouse stays yours, and you can keep typing in your window while it works in another.

## Install

You need Windows 10 or 11 (x64), [Claude Code](https://code.claude.com), and [uv](https://docs.astral.sh/uv/) or
Python 3.11+ (64-bit).

```powershell
git clone --depth 1 https://github.com/ardahimself/freefall.git
cd freefall\freefall-live
powershell -ExecutionPolicy Bypass -File install.ps1 -Register
```

Then start a new Claude Code session. Or give Claude [HOWTO.md](HOWTO.md) and let it do the setup.

## Use

Just ask:

- "Open YouTube and search for lofi"
- "Move Spotify to my second screen"
- "Scroll down and read me the comments"
- "Turn the volume down to 30"

**Press Esc twice to stop it at any time.**

## Good to know

- A few places only react to the real mouse, such as 3D views. It borrows yours there, once you have let go of it.
- It asks before sending, deleting or installing something. It does not pay, and it does not type passwords.
- Claude sees pictures of the window it is working in.
- The input DLL is unsigned, so your antivirus may ask about it. Its source is in [native](native/src/lib.rs).
- On-screen messages are in Turkish.

To remove it, run `install.ps1 -Unregister` and delete the folder.

Unofficial fork of [Freefall](https://github.com/walidboulanouar/freefall). [MIT license](LICENSE).
