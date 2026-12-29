"""Claude Code ↔ Arixsa araç köprüsü (MCP, stdio → Unix soketi).

Claude Code araçları MCP sunucusundan alır ve sunucuyu kendisi alt süreç olarak
başlatır. Araçlarımız ise onay kapısı, arayüz ve hatırlatıcılarla birlikte ANA
süreçte yaşıyor. Bu yüzden iki parça var:

* `AracSunucusu` ana süreçte çalışır, MCP isteklerini cevaplar.
* Bu dosya doğrudan çalıştırılınca yalnızca bayt taşır: Claude'un stdio'su ↔
  soket. Bilerek sıfır bağımlılık: `python -I -S` ile milisaniyede açılır.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger("jarvis.brain")

SUNUCU_ADI = "arixsa"
# Varsayılan 64 KB satır sınırı dosya okuma sonuçlarında aşılıyor.
SATIR_SINIRI = 16 * 1024 * 1024


class AracSunucusu:
    """Araçları MCP üzerinden sunar. Çağrılar `arac.call()`'a gider, yani onay
    kapısı (registry._kapiyla_sar) diğer beyinlerdekiyle aynıdır."""

    def __init__(
        self, araclar: list[Any], arac_basladi: Callable[[str], None] = lambda ad: None
    ) -> None:
        self._araclar = {t.name: t for t in araclar}
        self._arac_basladi = arac_basladi
        self._sunucu: asyncio.Server | None = None
        self._gorevler: set[asyncio.Task] = set()
        self._yazicilar: set[asyncio.StreamWriter] = set()

    async def baslat(self, soket: Path) -> None:
        self._sunucu = await asyncio.start_unix_server(
            self._baglanti, path=str(soket), limit=SATIR_SINIRI
        )
        soket.chmod(0o600)

    def kopar(self) -> None:
        """Süren araç çağrılarını iptal et: bekleyen onay penceresi de kapanır."""
        for g in list(self._gorevler):
            g.cancel()
        for y in list(self._yazicilar):
            y.close()

    async def kapat(self) -> None:
        self.kopar()
        if self._sunucu is not None:
            self._sunucu.close()
            self._sunucu = None

    async def _baglanti(
        self, okur: asyncio.StreamReader, yazar: asyncio.StreamWriter
    ) -> None:
        self._yazicilar.add(yazar)
        try:
            while satir := await okur.readline():
                try:
                    istek = json.loads(satir)
                except json.JSONDecodeError:
                    log.warning("Araç köprüsü: çözümlenemeyen satır")
                    continue
                if "id" not in istek or "method" not in istek:
                    continue  # bildirim ya da cevap
                # Ayrı görev: paralel araç çağrıları birbirini beklemesin.
                g = asyncio.create_task(self._cevapla(istek, yazar))
                self._gorevler.add(g)
                g.add_done_callback(self._gorevler.discard)
        except (ConnectionError, ValueError) as exc:
            log.debug("Araç köprüsü bağlantısı bitti: %s", exc)
        finally:
            self._yazicilar.discard(yazar)
            yazar.close()

    async def _cevapla(self, istek: dict, yazar: asyncio.StreamWriter) -> None:
        govde: dict[str, Any] = {"jsonrpc": "2.0", "id": istek["id"]}
        params = istek.get("params") or {}
        match istek["method"]:
            case "initialize":
                govde["result"] = {
                    "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": SUNUCU_ADI, "version": "1"},
                }
            case "ping":
                govde["result"] = {}
            case "tools/list":
                govde["result"] = {
                    "tools": [
                        {
                            "name": t.name,
                            "description": t.description or "",
                            "inputSchema": t.input_schema,
                        }
                        for t in self._araclar.values()
                    ]
                }
            case "tools/call":
                metin, hata = await self._calistir(
                    params.get("name", ""), params.get("arguments") or {}
                )
                govde["result"] = {
                    "content": [{"type": "text", "text": metin}],
                    "isError": hata,
                }
            case _:
                govde["error"] = {"code": -32601, "message": "Desteklenmeyen yöntem"}
        if yazar.is_closing():
            return
        try:
            yazar.write(json.dumps(govde, ensure_ascii=False).encode() + b"\n")
            await yazar.drain()
        except ConnectionError:
            log.debug("Araç sonucu iletilemedi: köprü kapandı")

    async def _calistir(self, ad: str, girdi: dict) -> tuple[str, bool]:
        arac = self._araclar.get(ad)
        if arac is None:
            log.warning("Model bilinmeyen araç istedi: %s", ad)
            return f"Araç bulunamadı: {ad}", True
        self._arac_basladi(ad)
        try:
            sonuc = await arac.call(girdi)
        except Exception as exc:  # noqa: BLE001 — araç hatası turu düşürmez
            log.exception("Araç '%s' hata verdi", ad)
            return f"Araç hatası ({ad}): {exc}", True
        if not isinstance(sonuc, str):
            sonuc = json.dumps(sonuc, ensure_ascii=False)
        return sonuc, False


def _tasi(soket_yolu: str) -> None:
    import os
    import socket
    import threading

    s = socket.socket(socket.AF_UNIX)
    s.connect(soket_yolu)

    def iceri() -> None:
        while veri := os.read(0, 65536):
            s.sendall(veri)
        s.shutdown(socket.SHUT_WR)

    threading.Thread(target=iceri, daemon=True).start()
    while veri := s.recv(65536):
        while veri:
            veri = veri[os.write(1, veri):]


if __name__ == "__main__":
    _tasi(sys.argv[1])
