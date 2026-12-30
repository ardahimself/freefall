"""Exact Turkish and English voice commands for the hands-free Windows client.

Pure parsing only. A caller listening in the background must check addressed()
before dispatching a command. Nothing from 'other' is an executable action.
"""

from __future__ import annotations

import re
import unicodedata

from . import instant
from .commands import MAX_TYPE_CHARS

BROWSER_SHORTCUTS = frozenset({"control+t", "control+f", "control+r", "alt+left", "alt+right"})
SHORTCUTS = BROWSER_SHORTCUTS | {
    "control+tab",
    "control+shift+tab",
    "control+z",
    "control+=",
    "control+-",
    "alt+tab",
    "control+c",
    "control+a",
}

_WAKE = re.compile(
    r"^(?:(?:hey|merhaba|selam)[ ,.!:…]+)?"
    r"(?:as{1,2}istant?(?:['’]?ım)?|(?:free|fri|firi)[ -]*f(?:[ao]ll?|old))"
    r"(?:[ ,.!?:;…–—]+|$)",
    re.I,
)
_DICTATE = re.compile(r"^(?:[şs]unu +yaz|yaz|type)(?: *[:,] *|\. +| +)(.+)$", re.I)
_FOLD = str.maketrans("çğıöşü’", "cgiosu'")


def addressed(text: str) -> tuple[bool, str]:
    """Match a complete wake word at the start, preserving the rest verbatim."""
    text = text.strip()
    wake = _WAKE.match(text)
    return (True, text[wake.end() :]) if wake else (False, text)


def _key(text: str) -> str:
    # Keyboard and ASR variants of Turkish I/İ and missing diacritics. This
    # normalization must never be applied to literal dictation or free speech.
    folded = unicodedata.normalize("NFC", text).lower().replace("i\u0307", "i").translate(_FOLD)
    return " ".join(folded.split())


def _aliases(groups: dict[str, tuple[str, ...]]) -> dict[str, str]:
    return {_key(phrase): name for name, phrases in groups.items() for phrase in phrases}


_CONTROLS = _aliases(
    {
        "pause": ("duraklat", "dinlemeyi duraklat", "bekle", "pause", "pause listening"),
        "resume": ("devam", "devam et", "dinlemeye devam et", "resume", "resume listening"),
        "stop": ("dur", "durdur", "dinlemeyi durdur", "dinlemeyi kapat", "stop", "stop listening"),
        "cancel": ("iptal", "iptal et", "vazgeç", "cancel", "never mind"),
        "status": (
            "durum",
            "durum nedir",
            "durum ne",
            "dinliyor musun",
            "beni duyuyor musun",
            "status",
            "are you listening",
            "can you hear me",
        ),
    }
)

_APPS = _aliases(
    {
        "notepad": (
            "notepad",
            "notepad'i",
            "notepadi",
            "notepad i",
            "not defteri",
            "not defterini",
            "not defteri'ni",
            "notdefteri",
            "notdefterini",
            "not pad",
            "note pad",
            "not ped",
            "not pedi",
        ),
        "calculator": (
            "calculator",
            "hesap makinesi",
            "hesap makinesini",
            "hesap makinası",
            "hesap makinasını",
            "hesap makinesi'ni",
            "hesap makinası'nı",
            "hesapmakinesi",
            "hesapmakinesini",
        ),
        "chrome": (
            "chrome",
            "c-rome",
            "cehrome",
            "google chrome",
            "chrome'u",
            "google chrome'u",
            "chromeu",
            "chrome u",
            "google chrome u",
            "krom",
            "kromu",
            "krom'u",
            "google krom",
            "google kromu",
            "google krom'u",
            "cehrom'e",
            "cehrime",
        ),
        "edge": ("edge", "microsoft edge", "edge'i", "microsoft edge'i", "edge i", "microsoft edge i", "edgi"),
        "explorer": (
            "explorer",
            "file explorer",
            "windows explorer",
            "dosya gezgini",
            "dosya gezginini",
            "dosya gezgini'ni",
            "windows gezgini",
            "windows gezginini",
            "dosya yöneticisi",
            "dosya yöneticisini",
        ),
    }
)

# Match only complete, positive verb forms at the end. A question, negation
# or extra clause that does not fit one of the exact requests is left alone.
_VERBS = _aliases(
    {
        "ac": ("açar", "açabilir", "açsana", "açsanıza", "açın"),
        "baslat": ("başlatır", "başlatabilir", "başlatsana", "başlatın"),
        "kaydir": ("kaydırır", "kaydırabilir", "kaydırsana", "kaydırın"),
        "gec": ("geçer", "geçebilir", "geçsene", "geçin"),
        "git": ("gider", "gidebilir", "gitsene", "gidin"),
        "don": ("döner", "dönebilir", "dönsene", "dönün"),
        "goster": ("gösterir", "gösterebilir", "göstersene", "gösterin"),
        "gotur": ("götürür", "götürebilir", "götürsene", "götürün"),
        "hesapla": ("hesaplar", "hesaplayabilir", "hesaplasana", "hesaplayın"),
        "tikla": ("tıklar", "tıklayabilir", "tıklasana", "tıklayın"),
        "sec": ("seçer", "seçebilir", "seçsene", "seçin"),
        "kopyala": ("kopyalar", "kopyalayabilir", "kopyalasana", "kopyalayın"),
        "yenile": ("yeniler", "yenileyebilir", "yenilesene", "yenileyin"),
        "al": ("alır", "alabilir", "alsana", "alın"),
        "et": ("eder", "edebilir", "etsene", "edin"),
        "yap": ("yapar", "yapabilir", "yapsana", "yapın"),
        "yakinlastir": ("yakınlaştırır", "yakınlaştırabilir", "yakınlaştırsana"),
        "uzaklastir": ("uzaklaştırır", "uzaklaştırabilir", "uzaklaştırsana"),
    }
)


def _spoken_request(key: str) -> str:
    """Normalize a few polite forms, never the literal text after 'type'."""
    key = re.sub(r"^(?:(?:can|could|would) you (?:please )?|(?:bana|benim icin) (?:lutfen )?)", "", key)
    key = re.sub(r",? (?:please|lutfen)$", "", key)
    stem, _, verb = key.rpartition(" ")
    if verb in ("misin", "misiniz", "musun", "musunuz"):
        stem, _, verb = stem.rpartition(" ")
        if verb.endswith("r") and verb in _VERBS:
            return (stem + " " + _VERBS[verb]).lstrip()
    elif joined := re.fullmatch(r"([a-z]+r)(?:misin|musun)(?:iz|uz)?", verb):
        if joined[1] in _VERBS:
            return (stem + " " + _VERBS[joined[1]]).lstrip()
    elif not verb.endswith("r") and verb in _VERBS:
        return (stem + " " + _VERBS[verb]).lstrip()
    return key


_DESKTOP = re.compile(
    r"(?:(?:beni )?masa ?ustu'?(?:me|ne) (?:git|gec|don|gotur)|masa ?ustu'?(?:mu|nu) (?:goster|ac)|masa sutume git"
    r"|(?:go (?:back )?to|switch to|take me to|show(?: me)?) (?:(?:the|my) )?desk ?top)"
)


def _small_numbers(units: str, tens: str) -> dict[str, int]:
    words = units.split()
    numbers = {word: i for i, word in enumerate(words)}
    for i, word in enumerate(tens.split(), start=len(words) // 10):
        numbers[word] = i * 10
        for j, unit in enumerate(words[1:10], start=1):
            numbers[f"{word} {unit}"] = i * 10 + j
    return numbers


_TR = _small_numbers(
    "sifir bir iki uc dort bes alti yedi sekiz dokuz", "on yirmi otuz kirk elli altmis yetmis seksen doksan"
)
_EN = _small_numbers(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen",
    "twenty thirty forty fifty sixty seventy eighty ninety",
)
_OPERATORS = re.compile(r"([+−–-]|\b(?:arti|eksi|plus|minus)\b)")


def _integer(term: str) -> int | None:
    if re.fullmatch(r"[0-9]{1,12}", term):
        return int(term)
    for numbers, hundred in ((_TR, "yuz"), (_EN, "hundred")):
        if term in numbers:
            return numbers[term]
        words = term.split()
        if words and words[0] == "yuz" and hundred == "yuz":
            words.insert(0, "bir")
        if len(words) >= 2 and words[1] == hundred and 1 <= numbers.get(words[0], 0) <= 9:
            rest = words[2:]
            if not rest:
                return numbers[words[0]] * 100
            if hundred == "hundred" and rest[0] == "and":
                rest = rest[1:]
            tail = numbers.get(" ".join(rest))
            if tail:
                return numbers[words[0]] * 100 + tail
    return None


def _calculate(key: str) -> str | None:
    """A complete sum/difference only. Never pass speech to a code evaluator."""
    key = re.sub(r"^(?:what is|what's|how much is|calculate|hesapla|sonucu nedir)[: ]+", "", key)
    key = re.sub(
        r" (?:kac(?: (?:eder|yapar|olur))?|ne (?:eder|yapar)|sonucu (?:nedir|kac)|hesapla|islemini yap|equals what)$",
        "",
        key,
    )
    # English compound numbers are often hyphenated by the transcriber.
    key = re.sub(
        r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)-(one|two|three|four|five|six|seven|eight|nine)\b",
        r"\1 \2",
        key,
    )
    parts = [piece.strip() for piece in _OPERATORS.split(key)]
    sign = 1
    if len(parts) > 2 and not parts[0] and parts[1] in ("-", "−", "eksi", "minus"):
        sign, parts = -1, parts[2:]
    if not 3 <= len(parts) <= 63:
        return None
    first = _integer(parts[0])
    if first is None:
        return None
    total = sign * first
    for op, operand in zip(parts[1::2], parts[2::2], strict=True):
        value = _integer(operand)
        if value is None:
            return None
        total += value if op in ("+", "arti", "plus") else -value
    return str(total)


# Only fixed English phrases reach instant.match. In particular, 'press',
# 'type' and 'open' never receive user-controlled arguments from this path.
_COMMANDS = _aliases(
    {
        "new tab": (
            "new tab",
            "open new tab",
            "open a new tab",
            "yeni sekme",
            "yeni sekme aç",
            "yeni bir sekme aç",
            "yeni tab aç",
            "new tab aç",
            "bir sekme aç",
            "bir yeni sekme aç",
            "yeni bir tab aç",
            "yeni sekmeyi aç",
        ),
        "next tab": (
            "next tab",
            "switch to the next tab",
            "go to the next tab",
            "sonraki sekme",
            "sonraki sekmeye geç",
            "bir sonraki sekmeye geç",
            "sonraki tab",
            "sonraki taba geç",
            "next sekme",
        ),
        "previous tab": (
            "previous tab",
            "prev tab",
            "switch to the previous tab",
            "go to the previous tab",
            "önceki sekme",
            "önceki sekmeye geç",
            "bir önceki sekmeye geç",
            "önceki tab",
            "önceki taba geç",
            "previous sekme",
        ),
        "find": ("find", "find on page", "find on this page", "sayfada ara", "bu sayfada ara"),
        "go back": ("go back", "go beck", "geri git", "önceki sayfaya dön"),
        "go forward": ("go forward", "ileri git"),
        "reload": (
            "reload",
            "refresh",
            "reload the page",
            "refresh the page",
            "sayfayı yenile",
            "yenile",
            "sayfayı refresh et",
        ),
        "undo": ("undo", "undo that", "geri al", "son işlemi geri al", "undo yap"),
        "zoom in": ("zoom in", "yakınlaştır", "zoom in yap"),
        "zoom out": ("zoom out", "uzaklaştır", "zoom out yap"),
        "press alt+tab": (
            "switch app",
            "switch apps",
            "switch window",
            "switch windows",
            "uygulama değiştir",
            "pencere değiştir",
            "uygulamalar arasında geçiş yap",
            "alt tab",
        ),
        "press control+c": ("copy", "copy selection", "kopyala", "seçimi kopyala", "copy yap"),
        "press control+a": ("select all", "tümünü seç", "hepsini seç", "select all yap", "metni seç"),
        "click": ("click", "left click", "tıkla", "sol tıkla", "sol klik"),
        "double click": ("double click", "double-click", "çift tıkla", "iki kez tıkla", "çift klik"),
        "right click": ("right click", "right-click", "sağ tıkla", "sağ klik"),
        "scroll down": (
            "scroll down",
            "scrolldown",
            "aşağı kaydır",
            "aşağıya kaydır",
            "sayfayı aşağı kaydır",
            "aşağı scroll yap",
            "scroll down yap",
            "aşağı scroll",
        ),
        "scroll up": (
            "scroll up",
            "scrollup",
            "yukarı kaydır",
            "yukarıya kaydır",
            "sayfayı yukarı kaydır",
            "yukarı scroll yap",
            "scroll up yap",
            "yukarı scroll",
        ),
    }
)


def parse(text: str, app: str = "") -> tuple[str, str]:
    """Parse one command. Scroll units are wheel notches, positive downward."""
    other = ("other", text.strip())
    if not text.isprintable() or len(text) > MAX_TYPE_CHARS + 64:
        return other
    request = addressed(text)[1]
    request = re.sub(r"^(?:please|l[üu]tfen),? +", "", request, flags=re.I)
    if match := _DICTATE.fullmatch(request):
        payload = match[1].strip()
        if payload and len(payload) <= MAX_TYPE_CHARS:
            return "dictate", payload
        return other

    key = _key(request.rstrip(".!?… ").replace(", ", " "))
    key = _spoken_request(key)
    if key in _CONTROLS:
        return _CONTROLS[key], ""
    if _DESKTOP.fullmatch(key):
        return "desktop", ""
    if _OPERATORS.search(key) and (answer := _calculate(key)) is not None:
        return "calculate", answer
    if launch := re.fullmatch(r"(?:open|launch|start) (?:the )?(.+)|(?:bir )?(.+) (?:ac|baslat)", key):
        target = _APPS.get(launch[1] or launch[2].removesuffix(" uygulamasini"))
        if target:
            return "launch", target

    command = _COMMANDS.get(key)
    if gentle := re.fullmatch(
        r"(?:(?:sayfayi|ekrani) )?biraz (asagi|asigi|yukari) kaydir|scroll (up|down) a (?:little|bit)", key
    ):
        command = "scroll up 1" if (gentle[1] or gentle[2]) in ("yukari", "up") else "scroll down 1"
    if amount := re.fullmatch(r"scroll (up|down) (?:by )?([0-9]{1,2})(?: notches)?", key):
        command = f"scroll {amount[1]} {amount[2]}"
    elif amount := re.fullmatch(
        r"(?:(?:sayfayi|ekrani) )?(?:([0-9]{1,2}) (?:kez )?)?(asagi|asigi|yukari)(?:ya)? (?:dogru )?kaydir",
        key,
    ):
        direction = "up" if amount[2] == "yukari" else "down"
        command = f"scroll {direction} {amount[1] or instant.DEFAULT_NOTCHES}"
    if not command:
        return other
    intent = instant.match(command, platform="windows", app=app)
    if not intent:
        return other
    if intent.kind == "scroll":
        return "scroll", str(intent.dy // instant.NOTCH_PX)
    if intent.kind == "click":
        return "click", "double" if intent.count == 2 else intent.button
    if intent.kind == "press":
        # A key chord is independent of frame dimensions.
        (line,) = instant.plan(intent, 1, 1)
        # Upstream's generic key parser spells Alt as Option even on Windows.
        combo = line.removeprefix("press ").replace("option+", "alt+")
        if combo in SHORTCUTS and (combo not in BROWSER_SHORTCUTS or instant.is_browser(app)):
            return "shortcut", combo
    return other
