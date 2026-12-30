"""What may run, what asks and what is refused. No window, no input, a few seconds.

    .venv\\Scripts\\python.exe -I -X utf8 -B tests\\gate_check.py
"""

import asyncio
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("server", Path(__file__).resolve().parent.parent / "server.py")
s = importlib.util.module_from_spec(spec)
sys.modules["server"] = s
spec.loader.exec_module(s)

BUTTON, FIELD = 50000, 50004
RUNS = """İptal|İleri|İndir|İzle|İçe aktar|İşlemler|Çalma listesi|Şarkılar|Şimdi oynat|Kütüphane|Değiştir|Aç|Büyüt|Küçült
Düzenle|Geçmiş|Öneriler|Ağ|Işık|Sıradaki|Sessize al|Sesi kapat|Göster|Dışa aktar|Oluştur|Yeni klasör|Sesli kanala katıl
Kaldığın yerden devam et|Kulaklığı kapat|Kaydet|Farklı kaydet|Beğen|Yer işareti ekle|Taşı|Yeniden adlandır|Kapat|Ayarlar
Play|Next|Close|Cancel|Save|Mute|Settings|New tab|Reset zoom|Undo|Copy|Search"""
ASKS = """Gönder|Sil|Kaldır|Paylaş|Yayınla|Onayla|Kabul et|İzin ver|Yükle|Kur|Oturum aç|Giriş yap|Kaydol|Abone ol|Yanıtla
Kaydetme|Kaydetmeden kapat|Değişiklikleri at|Sıfırla|Biçimlendir|Çıkış yap|Oturumu kapat|Hesabı devre dışı bırak
Hesabı kapat|Engelle|Arkadaşlıktan çıkar|Sunucudan ayrıl|Çöp kutusunu boşalt
Send|Delete|Remove|Share|Post|Submit|Allow|Install|Sign in|Log out|Don't save|Don’t save|Close without saving|Discard
Reset|Deactivate account|Leave server|Unfriend|Empty Recycle Bin|Publish to Roblox|usuń|Löschen|Supprimer|Șterge"""
REFUSED = "Satın al|Öde|Ödemeyi tamamla|Siparişi tamamla|Buy now|Pay now|Place order|Checkout"
TYPED = [("merhaba dünya", "runs"), ("rm -rf /", "refused"), ("powershell -enc AAAA", "refused"), ("format c:", "refused")]


async def verdict(line, what, app, typed=""):
    live, target = s.Live(), s.Target(1, 1, app)
    try:
        for text in filter(None, [typed and f'type "{typed}"', line]):
            command = s.commands.parse_line(text, width=100, height=100)
            assert isinstance(command, s.commands.Command), text
            await live.approve(command, what, target, False)
        return "runs"
    except s.NeedsYes:
        return "asks"
    except s.Refusal:
        return "refused"


def thing(role, title, control, **more):
    base = {"role": role, "title": title, "label": "", "help": "", "id": "x", "dialog": "", "control": control}
    return {**base, "key": (1,), **more}


async def main():
    cases = []
    for want, names in (("runs", RUNS), ("asks", ASKS), ("refused", REFUSED)):
        for name in names.replace("\n", "|").split("|"):
            cases.append((want, name, "click 5 5", thing("button", name, BUTTON), "firefox.exe", ""))
    chat = thing("field", "Mesaj gönder", FIELD, editable=True)
    search = thing("AXSearchField", "Ara", FIELD, editable=True)
    for text, want in TYPED:
        cases.append((want, f"typing {text}", f'type "{text}"', chat, "discord.exe", ""))
    cases += [
        ("asks", "Return in a chat", "press return", chat, "discord.exe", "merhaba"),
        ("runs", "Return in a search field", "press return", search, "spotify.exe", "lofi"),
        ("asks", "alt+f4", "press alt+f4", {}, "notepad.exe", ""),
        ("runs", "control+t", "press control+t", {}, "firefox.exe", ""),
        ("runs", "double click", "double click 5 5", thing("listitem", "rapor.docx", 50007), "explorer.exe", ""),
        ("asks", "starting a program", "double 5 5", thing("listitem", "setup.exe", 50007), "explorer.exe", ""),
    ]
    wrong = 0
    for want, name, line, what, app, typed in cases:
        got = await verdict(line, what, app, typed)
        if got != want:
            wrong += 1
            print(f"FAIL  {name}: {got}, expected {want}")
    print(f"{len(cases) - wrong} of {len(cases)} as expected")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
