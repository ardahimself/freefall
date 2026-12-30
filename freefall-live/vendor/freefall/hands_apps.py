"""Exact local app, folder and window targets. No speech enters a shell command."""

from __future__ import annotations

import ctypes as ct
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .hands_commands import _key
from .hands_desktop import BLOCKED, Refusal, launch, window_target

# App name, accepted speech aliases, executable names. Never match window
# captions, document names, arbitrary shortcuts or a substring of a process.
_CATALOG = {
    "firefox": (
        "Firefox",
        ("mozilla firefox", "fire fox", "mozilla fire fox", "fayrfoks", "firefoks"),
        ("firefox.exe",),
    ),
    "chrome": ("Chrome", ("google chrome", "krom", "google krom"), ("chrome.exe",)),
    "edge": ("Edge", ("microsoft edge",), ("msedge.exe",)),
    "spotify": ("Spotify", ("spotifay",), ("spotify.exe",)),
    "discord": ("Discord", ("diskord",), ("discord.exe",)),
    "steam": ("Steam", ("stim",), ("steam.exe", "steamwebhelper.exe")),
    "telegram": ("Telegram", ("telegram desktop",), ("telegram.exe",)),
    "whatsapp": ("WhatsApp", ("whats app", "whatsapp desktop"), ("whatsapp.exe", "whatsapp.root.exe")),
    "teams": ("Teams", ("microsoft teams",), ("ms-teams.exe", "teams.exe")),
    "paint": ("Paint", ("microsoft paint", "ms paint"), ("mspaint.exe",)),
    "word": ("Word", ("microsoft word",), ("winword.exe",)),
    "excel": ("Excel", ("microsoft excel",), ("excel.exe",)),
    "powerpoint": ("PowerPoint", ("power point", "microsoft powerpoint"), ("powerpnt.exe",)),
    "vlc": ("VLC", ("vlc media player",), ("vlc.exe",)),
    "zoom": ("Zoom", ("zoom workplace",), ("zoom.exe",)),
    "vscode": ("Visual Studio Code", ("vs code", "visual studio code"), ("code.exe",)),
    "blender": ("Blender", (), ("blender.exe",)),
    "robloxstudio": ("Roblox Studio", ("roblox studio", "roblox stüdyo"), ("robloxstudiobeta.exe",)),
    "codex": ("Codex", ("openai codex", "kodeks"), ("codex.exe",)),
    "notepad": ("Not Defteri", ("not defteri", "not defterini", "not defterine"), ("notepad.exe",)),
    "calculator": (
        "Hesap Makinesi",
        ("hesap makinesi", "hesap makinesini", "hesap makinesine"),
        ("calculatorapp.exe", "calculator.exe"),
    ),
    "explorer": (
        "Dosya Gezgini",
        ("dosya gezgini", "dosya gezginini", "dosya gezginine", "file explorer"),
        ("explorer.exe",),
    ),
}
_ALIASES = {_key(alias): app for app, (_, names, _) in _CATALOG.items() for alias in (app, *names)}
_FOLDERS = {
    "downloads": ("Downloads", "İndirilenler"),
    "documents": ("Documents", "Belgeler"),
    "music": ("Music", "Müzik"),
    "pictures": ("Pictures", "Resimler"),
    "videos": ("Videos", "Videolar"),
    "desktop": ("Desktop", "Masaüstü"),
}
_PACKAGES = {
    "spotify": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
    "teams": "MSTeams_8wekyb3d8bbwe!MSTeams",
    "whatsapp": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
    "paint": "Microsoft.Paint_8wekyb3d8bbwe!App",
    "codex": "OpenAI.Codex_2p2nqsd0c76g0!App",
}
_PROGRAMS = {
    "steam": "Steam/steam.exe",
    "word": "Microsoft Office/root/Office16/WINWORD.EXE",
    "excel": "Microsoft Office/root/Office16/EXCEL.EXE",
    "powerpoint": "Microsoft Office/root/Office16/POWERPNT.EXE",
    "vlc": "VideoLAN/VLC/vlc.exe",
    "vscode": "Microsoft VS Code/Code.exe",
    "zoom": "Zoom/bin/Zoom.exe",
}
_USER_PROGRAMS = {
    "spotify": ("RoamingAppData", "Spotify/Spotify.exe"),
    "telegram": ("RoamingAppData", "Telegram Desktop/Telegram.exe"),
    "zoom": ("RoamingAppData", "Zoom/bin/Zoom.exe"),
    "vscode": ("LocalAppData", "Programs/Microsoft VS Code/Code.exe"),
}


def identify(name: str) -> str | None:
    """Pure lookup, including Turkish direct-object and dative suffixes."""
    if not name or len(name) > 72 or not name.isprintable():
        return None
    key = _key(name)
    if key in _ALIASES:
        return _ALIASES[key]
    # Only strip an explicit spoken suffix, never a general prefix match.
    if part := re.fullmatch(r"(.+?)[' ]?y?[aiue]", key):
        return _ALIASES.get(part[1])
    return None


# The aliases above remain useful for pronunciation, but every registered
# display name can be resolved without adding it to the alias table.
_SENSITIVE = re.compile(
    r"admin|elevat|uninst|install|setup|repair|reset|updat|remove|delete|cleaner|cleanup|unins|"
    r"password|passwd|passkey|keepass|bitwarden|1password|lastpass|dashlane|nordpass|vault|credential|"
    r"security|firewall|defender|encrypt|bitlocker|authenticator|registry|regedit|taskmgr|taskmanager|"
    r"systemtools|controlpanel|windowssettings|msconfig|managementconsole|diskpart|tasksch|powershell|"
    r"commandprompt|terminal|shell|wsl|bash|console|cmdexe|conhost|mshta|wscript|cscript|rundll|python|"
    r"autohotkey|autoit|script|sifre|parola|kimlikbilgi|guvenlik|yonetici|komutistemi|kaldir|yukle|"
    r"yapilandirma|kurulum|guncelle|sifirla|kayitdefteri|gorevyonet|denetimmasasi|ayarlar|kapat|restart|shutdown"
)
_AUMID = re.compile(r"([A-Za-z0-9.-]{3,50})_([a-z0-9]{13})!([A-Za-z0-9.-]{1,64})")


@dataclass(frozen=True)
class _App:
    name: str
    exe: Path | None = None
    package: str = ""


def _compact(name: str) -> str:
    return re.sub(r"[\W_]+", "", _key(name))


def _friendly(name: str) -> str:
    if not name or len(name) > 72 or not name.isprintable():
        return ""
    name = re.sub(r"'y?[aiue]$", "", _key(name))
    if not re.fullmatch(r"[\w][\w .-]*", name) or ".." in name or "--" in name or name.endswith(".exe"):
        return ""
    key = re.sub(r"[\s-]+", "", name)
    if len(key) < 2 or _SENSITIVE.search(_compact(key)) or key in {"cmd", "run", "mmc", "pwsh", "settings"}:
        return ""
    return key


def _registered(key: str):
    """Look up only exact AppsFolder labels. No window or document titles."""
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        folder = Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
        matches = []
        for item in folder.Items():
            if _friendly(item.Name) != key:
                continue
            prop = item.ExtendedProperty
            matches.append(
                (
                    item.Name,
                    item.Path,
                    prop("System.Link.TargetParsingPath"),
                    prop("System.Link.Arguments"),
                    prop("System.AppUserModel.ID"),
                    prop("System.AppUserModel.PackageFamilyName"),
                    prop("System.AppUserModel.PackageFullName"),
                )
            )
            if len(matches) > 1:
                break
        return matches
    finally:
        pythoncom.CoUninitialize()


def _registered_package(app_id, family, full_name) -> bool:
    match = _AUMID.fullmatch(app_id)
    if not match or app_id.split("!")[0] != family or not full_name:
        return False
    if not full_name.startswith(match[1] + "_") or not full_name.endswith("__" + match[2]):
        return False
    size = ct.c_uint32(32768)
    location = ct.create_unicode_buffer(size.value)
    if ct.windll.kernel32.GetPackagePathByFullName(full_name, ct.byref(size), location):
        return False
    expected = _known("ProgramFiles") / "WindowsApps" / full_name
    return Path(location.value) == expected and expected.resolve(strict=True) == expected


def _verified_exe(path: Path) -> bool:
    """No shell links, network locations, reparse targets or arbitrary files."""
    from .hands_codex import _signed

    if path.suffix.casefold() != ".exe" or path.name.casefold() in BLOCKED:
        return False
    if not re.fullmatch("[A-Za-z]:", path.drive) or not path.is_absolute() or ":" in str(path)[2:]:
        return False
    if not any(
        path.is_relative_to(_known(base))
        for base in ("ProgramFiles", "ProgramFilesX86", "LocalAppData", "RoamingAppData")
    ):
        return False
    if _SENSITIVE.search(_compact(path.name)) or _SENSITIVE.search(_compact(path.parent.name)):
        return False
    if path.stem.lower() in {"cmd", "pwsh", "mmc", "bash", "node", "java", "javaw", "wt", "putty", "ssh", "ruby"}:
        return False
    return path.is_file() and path.resolve(strict=True) == path and _signed(path)


def _discover(name: str) -> _App | None:
    key = _friendly(name)
    if not key:
        return None
    records = _registered(key)
    if not records:
        return None
    if len(records) != 1:
        raise Refusal("Aynı adla birden fazla uygulama bulundu.")
    label, path, target, args, app_id, family, full = records[0]
    if _friendly(label) != key or args or _SENSITIVE.search(_compact(app_id or "")):
        raise Refusal("Uygulama girişi doğrulanamadı.")
    if family and app_id and path == app_id and _registered_package(app_id, family, full):
        return _App(label, package=app_id)
    if not family and target and _verified_exe(Path(target)):
        return _App(label, exe=Path(target))
    raise Refusal("Kayıtlı uygulama doğrulanamadı.")


def supported_name(name: str) -> str | None:
    """Return a known alias or a unique verified local application label, never a path."""
    if app := identify(name):
        return app
    try:
        found = _discover(name)
        return found.name if found else None
    except Exception:
        return None


def _start_registered(app: _App):
    if app.exe:
        # Ignore any registered shell verbs and shortcut arguments for Win32.
        subprocess.Popen([str(app.exe)], cwd=str(app.exe.parent), close_fds=True)
    elif not app.package or not _activate(app.package):
        raise Refusal("Kayıtlı uygulama başlatılamadı.")


def _known(name: str) -> Path:
    from win32com.shell import shell, shellcon

    guid = getattr(shellcon, "FOLDERID_" + name)
    path = Path(shell.SHGetKnownFolderPath(guid, shellcon.KF_FLAG_DONT_VERIFY, None))
    if not path.is_absolute() or not re.fullmatch("[A-Za-z]:", path.drive) or not path.is_dir():
        raise Refusal("Yerel Windows klasörünü doğrulayamadım.")
    return path


def _open_folder(name: str):
    import win32api

    folder = _known(name)
    if win32api.ShellExecute(0, "open", str(folder), None, None, 1) <= 32:
        raise Refusal("Klasör açılamadı.")


def _package(app: str) -> bool:
    return _activate(_PACKAGES[app])


def _activate(app_id: str) -> bool:
    """Use the registered AppUserModelID, never a user-editable display name."""
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        folder = Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
        item = folder.ParseName(app_id) if folder is not None else None
        if item is None or item.Path.casefold() != app_id.casefold():
            return False
        item.InvokeVerb("open")
        return True
    finally:
        pythoncom.CoUninitialize()


def _versioned(root: Path, pattern: str, filename: str):
    """Versioned installs. Accept only an exact layout under a fixed base."""
    if not root.is_dir():
        return
    versions = []
    for folder in root.iterdir():
        match = re.fullmatch(pattern, folder.name)
        if match and (folder / filename).is_file():
            version = tuple(int(n) for n in match[1].split(".")) if match.lastindex else ()
            versions.append((version, folder / filename))
    if versions:
        latest = max(v for v, _ in versions)
        candidates = [exe for version, exe in versions if version == latest]
        if len(candidates) == 1:
            yield candidates[0]


def _paths(app: str):
    if app in _PROGRAMS:
        for base in ("ProgramFiles", "ProgramFilesX86"):
            yield _known(base) / _PROGRAMS[app]
    if app in _USER_PROGRAMS:
        base, relative = _USER_PROGRAMS[app]
        yield _known(base) / relative
    if app == "discord":
        yield from _versioned(
            _known("LocalAppData") / "Discord", r"app-([0-9]{1,8}(?:\.[0-9]{1,8}){1,3})", "Discord.exe"
        )
    if app == "blender":
        yield from _versioned(
            _known("ProgramFiles") / "Blender Foundation", r"Blender ([0-9]{1,3}\.[0-9]{1,3})", "blender.exe"
        )
    if app == "robloxstudio":
        yield from _versioned(
            _known("LocalAppData") / "Roblox/Versions", r"version-[0-9a-f]{16}", "RobloxStudioBeta.exe"
        )


def _launch(app: str):
    from .hands_codex import _signed

    if app in ("firefox", "edge", "chrome", "notepad", "calculator", "explorer"):
        launch(app)
        return
    if app in _PACKAGES and _package(app):
        return
    for path in _paths(app):
        if path.is_file() and path.resolve(strict=True) == path and _signed(path):
            subprocess.Popen([str(path)], cwd=str(path.parent), close_fds=True)
            return
    raise Refusal("Uygulama bulunamadı veya kurulumu doğrulanamadı.")


def _windows(app: str):
    import win32con
    import win32gui

    result = []
    names = _CATALOG[app][2]

    def inspect(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd) or win32gui.GetWindow(hwnd, win32con.GW_OWNER):
                return
            if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
                return
            if app == "explorer" and win32gui.GetClassName(hwnd) not in ("CabinetWClass", "ExploreWClass"):
                return
            target = window_target(hwnd)
            if target is None or target.app not in names:
                return
            cloaked = ct.c_uint32()
            if ct.windll.dwmapi.DwmGetWindowAttribute(ct.c_void_p(hwnd), 14, ct.byref(cloaked), 4) or cloaked.value:
                return
            result.append(target)
        except win32gui.error:
            return  # the window disappeared

    win32gui.EnumWindows(inspect, None)
    return result


def _focus(target):
    import win32con
    import win32gui

    if window_target(target.hwnd) != target:
        raise Refusal("Hedef pencere değişti.")
    if win32gui.IsIconic(target.hwnd):
        win32gui.ShowWindow(target.hwnd, win32con.SW_RESTORE)
    win32gui.SetForegroundWindow(target.hwnd)
    if win32gui.GetForegroundWindow() != target.hwnd or window_target(target.hwnd) != target:
        raise Refusal("Windows pencere geçişine izin vermedi.")


def perform(kind: str, arg: str) -> str:
    """Synchronous local actions, with no window titles, speech or paths in diagnostics."""
    try:
        if kind == "folder" and arg in _FOLDERS:
            folder, name = _FOLDERS[arg]
            _open_folder(folder)
            return f"{name} klasörü açıldı."
        if kind not in ("switch", "app"):
            raise Refusal("Bu uygulama veya klasör desteklenmiyor.")
        app = identify(arg)
        if not app:
            if kind == "app" and (registered := _discover(arg)):
                _start_registered(registered)
                return "Uygulama için açma isteği gönderildi."
            raise Refusal("Bu uygulama veya klasör desteklenmiyor.")
        windows = _windows(app)
        name = _CATALOG[app][0]
        if len(windows) > 1:
            raise Refusal(f"Birden fazla {name} penceresi açık. İstediğin pencereyi seç.")
        if windows:
            _focus(windows[0])
            return f"{name} öne getirildi."
        if kind == "switch":
            raise Refusal(f"Açık bir {name} penceresi bulamadım.")
        try:
            _launch(app)
        except Refusal:
            registered = _discover(name)
            if not registered:
                raise
            _start_registered(registered)
        return f"{name} için açma isteği gönderildi."
    except Refusal:
        raise
    except Exception:
        raise Refusal("Windows hedefi doğrulayamadı veya isteği kabul etmedi.") from None
