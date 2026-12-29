"""Eklentiyi gerçek Chromium'da dener. Çalıştırma: scripts/tarayici_dene.sh (Docker)."""

from __future__ import annotations

import asyncio
import http.server
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

from jarvis.security.policy import Politika, politika_ayarla
from jarvis.tarayici import KOPRU, TarayiciHatasi, kur
from jarvis.tools import tarayici as t
from jarvis.tools.registry import KAYIT

KOK = "http://ornek.test:8000"
ANA = """<title>Deneme Sitesi</title><main><h1>Merhaba dünya</h1><p>UZUN</p>
<a href="/ikinci" onclick="fetch('/onclick')">İkinci sayfa</a>
<a href="/yeni" target="_blank">Yeni sekme sil</a>
<form action="/ara"><input name="q" placeholder="Sitede ara" value="gizli taslak"></form>
<input type="password" placeholder="Parola">
<div contenteditable="true" aria-label="Yorum">eski</div>
<div style="height:3000px"></div>
<button onclick="document.title='basıldı';fetch('/dugme')">Alttaki düğme</button>
<button onclick="fetch('/degisen')">Oynat</button>
<div style="position:relative;width:200px;height:40px">
<button style="position:absolute;inset:0" onclick="fetch('/ortulu')">Örtülü</button>
<div style="position:absolute;inset:0;background:#fff"></div></div></main>
""".replace("UZUN", "Uzun yazı. " * 60)
SAYFALAR = {
    "/": ANA,
    "/ikinci": "<title>İkinci</title><main>İkinci sayfadasın</main>",
    "/ara": "<title>Sonuç</title>Arama sonucu",
    "/yeni": "<title>Yeni</title>Yeni sekme içi",
}
istekler: list[str] = []
hatalar: list[str] = []


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        istekler.append(urllib.parse.unquote_plus(self.path))
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(SAYFALAR.get(self.path.split("?")[0], "").encode())

    def log_message(self, *a):
        pass


class Evet:
    async def sor(self, *a):
        return True


async def cagir(ad, **p):
    return await KAYIT[f"tarayici_{ad}"].tool.call(p)


def no(etiket):
    return next(i for i, o in enumerate(t._sayfa.ogeler, 1) if o["etiket"] == etiket)


def bak(ad, tamam, cevap=""):
    print("OK  " if tamam else "HATA", ad, flush=True)
    if not tamam:
        hatalar.append(ad)
        print("    ", cevap[:800], istekler)


async def tikla(etiket):
    cevap = await cagir("tikla", numara=no(etiket))
    await asyncio.sleep(0.3)
    return cevap


async def main():
    ayar = Path.home() / ".config/chromium"
    ayar.mkdir(parents=True, exist_ok=True)
    kur.kur()
    await KOPRU.baslat()
    e = kur.dizin() / "eklenti"
    gunluk = Path("/tmp/chromium.log")
    with gunluk.open("w") as f:
        tarayici = subprocess.Popen(
            ["chromium", "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
             "--password-store=basic", f"--user-data-dir={ayar}", f"--load-extension={e}",
             "--host-resolver-rules=MAP ornek.test 127.0.0.1", f"{KOK}/kullanici"],
            stdout=f, stderr=f,
        )
    son = time.monotonic() + 30
    while not KOPRU.bagli and time.monotonic() < son:
        await asyncio.sleep(0.1)
    bak("eklenti bağlandı", KOPRU.bagli, gunluk.read_text()[-1500:])
    if not KOPRU.bagli:
        return

    r = await cagir("oku")
    bak("kullanıcının sekmesi görünmez", "açık sayfa yok" in r, r)
    r = await cagir("ac", adres=f"{KOK}/")
    bak("sayfa okundu", "Merhaba dünya" in r and "Deneme Sitesi" in r, r)
    bak("alandaki yazı okunmaz", "gizli taslak" not in r, r)
    bak("parola alanı gizli", t._sayfa.ogeler[no("Parola") - 1]["gizli"])
    r = await tikla("Alttaki düğme")
    bak("ekran dışındaki düğmeye basıldı", "/dugme" in istekler and "basıldı" in r, r)
    r = await tikla("Örtülü")
    bak("örtülü düğmeye basılmaz", "/ortulu" not in istekler and "örtülü" in r, r)
    r = await t._yap("tikla", t._sayfa, no("Oynat"), "Başka")
    bak("değişen düğmeye basılmaz", "/degisen" not in istekler and "değişti" in r, r)
    r = await cagir("yaz", numara=no("Yorum"), metin="Güzel yazı, ığüşöç")
    bak("düzenlenebilir alana yazıldı", "Güzel yazı, ığüşöç" in r and "eski" not in r, r)
    r = await cagir("yaz", numara=no("Sitede ara"), metin="çay & şeker", gonder=True)
    bak("arama gönderildi", "/ara?q=çay & şeker" in istekler and "Arama sonucu" in r, r)
    r = await cagir("gezin", yon="geri")
    bak("geri", "Merhaba" in r, r)
    r = await cagir("gezin", yon="aşağı")
    bak("kaydırma", "Merhaba" in r, r)
    r = await tikla("İkinci sayfa")
    bak("bağlantıya gidildi, sitenin tıklama kodu çalışmadı",
        "İkinci sayfadasın" in r and "/onclick" not in istekler, r)
    r = await cagir("gezin", yon="geri")
    bak("bağlantıdan geri", "Merhaba" in r, r)
    r = await tikla("Yeni sekme sil")
    bak("sitenin açtığı sekme okunur", "Yeni sekme içi" in r, r)
    r = await cagir("gezin", yon="kapat")
    bak("sekme kapandı", "kapatıldı" in r, r)
    r = await cagir("oku")
    bak("önceki sekmeye dönüldü", "Merhaba" in r, r)
    for ad, islem, p in [("bilinmeyen işlem", "evaluate", {}),
                         ("chrome:// sayfası", "ac", {"adres": "chrome://settings"})]:
        try:
            await KOPRU.iste(islem, **p)
            bak(f"{ad} reddedilir", False)
        except TarayiciHatasi:
            bak(f"{ad} reddedilir", True)
    tarayici.terminate()
    await asyncio.sleep(1.5)
    r = await cagir("oku")
    bak("tarayıcı kapanınca açık hata", "bağlı değilim" in r, r)


threading.Thread(
    target=http.server.ThreadingHTTPServer(("127.0.0.1", 8000), Site).serve_forever, daemon=True
).start()
politika_ayarla(Politika(Evet()))
asyncio.run(main())
sys.exit(bool(hatalar))
