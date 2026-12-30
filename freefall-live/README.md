# freefall-live

Hands-free control of a Windows PC for Claude Code. An MCP server that lets Claude open apps, click, type, scroll and
manage windows while you watch: it moves the real mouse pointer, shows its own arrow labelled "Claude" and a small card
that says what it is doing. You talk or write to Claude, Claude picks the steps, everything runs on your own machine.

This folder is an unofficial addition to a fork of [Freefall](https://github.com/walidboulanouar/freefall). It uses
Freefall's command grammar and safety gate. It is not made or supported by the Freefall maintainers.

**Setting it up with an agent?** Give Claude [HOWTO.md](HOWTO.md) (Turkish). It covers setup, use and troubleshooting.

## Set up

Needs Windows 10 or 11 (x64) and either [uv](https://docs.astral.sh/uv/) or 64-bit Python 3.11 or newer.

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -Register
```

This creates `.venv` in this folder, installs hash-pinned packages, checks that everything loads and adds the server to
Claude Code for your user. Start a new Claude Code session afterwards. Keep the folder where it is, or run `-Unregister`
and set it up again. Removing it: `-Unregister`, then delete the folder.

## Safety

- **Esc twice stops Claude at once.** Any key, click or wheel turn of yours also interrupts the step in progress.
- Sending, deleting, installing, signing in and similar steps wait for your yes. Paying and buying are refused.
- Password, card and ID fields are refused, as are terminals, password managers, the Claude and Codex apps and the
  Roblox player.
- **Pictures of your windows go to Claude**, because that is how it sees. Only the window it works in is captured, never
  the whole desktop.
- The checks read button names and labels. They can miss a badly labelled button, so keep an eye on the screen.
- `bin/freefall_hands.dll` holds a keyboard and mouse hook (for Esc and for noticing you). It logs nothing and has no
  network code. It is unsigned, so antivirus software may question it. Source: [native/src/lib.rs](native/src/lib.rs),
  built with `cargo build --release` in `native/`.

## Limits

- Messages on screen and refusals are in Turkish.
- No dragging, no Windows key combinations (the `window` tool covers the common ones), no windows running as
  administrator.
- Some apps, Roblox Studio among them, often do not list their buttons. Claude then goes by the picture.

## What is in here

| Path | What it is |
| --- | --- |
| `server.py` | The MCP server: looking, acting, windows, confirmations |
| `overlay.py` | The arrow and the card. Only draws |
| `vendor/freefall/` | The Freefall modules it needs, from upstream commit `67d3757`, plus three `hands_*` modules |
| `bin/`, `native/` | The input DLL and its Rust source |
| `tests/live_check.py` | End-to-end check against its own test window |

MIT licensed, like Freefall. See [LICENSE](LICENSE).
