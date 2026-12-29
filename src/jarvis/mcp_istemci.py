"""MCP istemcisi — harici araç sunucularını JARVIS'in araç kaydına bağlar.

Her `[[mcp.sunucular]]` girdisi bir alt süreç olarak başlatılır (stdio), araç
listesi alınır ve her araç `sunucu__arac` adıyla `KAYIT`'a eklenir. Beyin
araçları `araclari_al()` ile aldığı için iki arka uç (Anthropic / OpenAI
uyumlu) da bu araçları ek kod olmadan görür.

Güvenlik (docs/kararlar.md K-005, K-031):

* **Varsayılan risk ORTA**: her MCP aracı onay ister. Onaysız çalışması
  istenen araçlar `dusuk_riskli` listesine kullanıcı tarafından yazılır.
  Sunucunun `read_only_hint` beyanı yükseltme için kullanılmaz; yalnızca
  `destructive_hint` riski YÜKSEK'e çıkarır (beyan aşağı değil, yukarı yönde
  güvenilir).
* **Çıktı güvenilmez içeriktir**: `sanitize.sarmala()` ile etiketlenir.
* **Ortam sızmaz**: alt süreç JARVIS'in ortamını devralmaz; yalnızca MCP
  SDK'sının temel değişkenleri (PATH, HOME…) + `ortam` listesindekiler gider.
* **Hızlı yola girmez**: harici araçların `ornekler`i yoktur.

Yaşam döngüsü: anyio tabanlı istemci bağlamları **aynı görevde** açılıp
kapanmalı. Bu yüzden sunuculara sırayla bağlanılır ve zaman aşımı
`asyncio.timeout` ile (yeni görev açmadan) uygulanır; `baglan()` ve
`kapat()` aynı görevden çağrılmalıdır (`Jarvis.run` / `gui_calistir`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import McpCfg, McpSunucu
from .security.policy import Risk
from .security.sanitize import sarmala
from .tools.registry import harici_arac_kaydet, kaydi_sil

log = logging.getLogger("jarvis.mcp")

_AYRAC = "__"
# Anthropic ve OpenAI araç adı sınırı: ^[a-zA-Z0-9_-]{1,64}$
_GECERSIZ_KARAKTER = re.compile(r"[^a-zA-Z0-9_-]")
_AZAMI_AD = 64
_AZAMI_ACIKLAMA = 1024


@dataclass
class SunucuDurumu:
    ad: str
    bagli: bool
    araclar: list[str] = field(default_factory=list)
    hata: str = ""


def arac_adi(sunucu: str, arac: str) -> str:
    """Modele gösterilecek, çakışmayan ve sağlayıcıların kabul ettiği ad."""
    return _GECERSIZ_KARAKTER.sub("_", f"{sunucu}{_AYRAC}{arac}")[:_AZAMI_AD]


def risk_belirle(sunucu: McpSunucu, arac: Any) -> Risk:
    """Risk kodda ve kullanıcı yapılandırmasıyla belirlenir, sunucu beyanıyla değil."""
    if arac.name in sunucu.dusuk_riskli:
        return Risk.DUSUK
    notlar = getattr(arac, "annotations", None)
    if notlar is not None and getattr(notlar, "destructive_hint", None):
        return Risk.YUKSEK
    return Risk.ORTA


def sonucu_metne_cevir(sonuc: Any) -> tuple[str, bool]:
    """`CallToolResult` → (metin, hata_mi). Görseller sesli asistanda işe
    yaramadığı için yalnızca adı geçer."""
    parcalar: list[str] = []
    for blok in getattr(sonuc, "content", None) or []:
        tur = getattr(blok, "type", "")
        if tur == "text":
            parcalar.append(blok.text)
        elif tur in ("image", "audio"):
            parcalar.append(f"[{tur}: {getattr(blok, 'mime_type', '?')}]")
        elif tur == "resource":
            kaynak = blok.resource
            metin = getattr(kaynak, "text", None)
            parcalar.append(metin if metin is not None else f"[kaynak: {kaynak.uri}]")
        elif tur == "resource_link":
            parcalar.append(f"[bağlantı: {blok.uri}]")
        else:
            parcalar.append(f"[{tur or 'bilinmeyen'} içerik]")

    if not parcalar:
        yapisal = getattr(sonuc, "structured_content", None)
        if yapisal is not None:
            parcalar.append(json.dumps(yapisal, ensure_ascii=False))

    return "\n".join(parcalar), bool(getattr(sonuc, "is_error", False))


def _sema_hazirla(sema: dict[str, Any] | None) -> dict[str, Any]:
    """Anthropic kök şemanın `type: object` olmasını şart koşar."""
    sema = dict(sema or {})
    sema.setdefault("type", "object")
    sema.setdefault("properties", {})
    return sema


def _ortam(sunucu: McpSunucu) -> dict[str, str]:
    """Yalnızca adı açıkça verilen değişkenler. Eksik olan uyarılır, uydurulmaz."""
    ortam: dict[str, str] = {}
    for ad in sunucu.ortam:
        deger = os.environ.get(ad)
        if deger is None:
            log.warning("MCP '%s': %s ortamda yok (secrets.env'e ekle)", sunucu.ad, ad)
            continue
        ortam[ad] = deger
    return ortam


class McpYoneticisi:
    def __init__(self, cfg: McpCfg) -> None:
        self._cfg = cfg
        self._yiginlar: list[AsyncExitStack] = []
        self._kayitli: list[str] = []
        self.durumlar: list[SunucuDurumu] = []

    @property
    def arac_sayisi(self) -> int:
        return len(self._kayitli)

    async def baglan(self) -> list[SunucuDurumu]:
        """Etkin sunuculara sırayla bağlanır. Bir sunucunun hatası diğerlerini
        ve JARVIS'in açılışını durdurmaz."""
        for sunucu in self._cfg.sunucular:
            if not sunucu.etkin:
                continue
            durum = await self._sunucuya_baglan(sunucu)
            self.durumlar.append(durum)
            if durum.bagli:
                log.info("MCP '%s' bağlandı: %d araç", sunucu.ad, len(durum.araclar))
            else:
                log.warning("MCP '%s' bağlanamadı: %s", sunucu.ad, durum.hata)
        return self.durumlar

    async def _sunucuya_baglan(self, sunucu: McpSunucu) -> SunucuDurumu:
        # Ağır içe aktarma yalnızca yapılandırılmış sunucu varsa yapılır.
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            return SunucuDurumu(
                sunucu.ad, False, hata="mcp paketi kurulu değil (uv sync --all-extras)"
            )

        yigin = AsyncExitStack()
        try:
            async with asyncio.timeout(self._cfg.baglanti_zaman_asimi_s):
                parametreler = StdioServerParameters(
                    command=sunucu.komut,
                    args=sunucu.argumanlar,
                    env=_ortam(sunucu),
                    cwd=str(Path(sunucu.dizin).expanduser()) if sunucu.dizin else None,
                )
                okuma, yazma = await yigin.enter_async_context(stdio_client(parametreler))
                oturum = await yigin.enter_async_context(
                    ClientSession(
                        okuma,
                        yazma,
                        read_timeout_seconds=self._cfg.cagri_zaman_asimi_s,
                    )
                )
                await oturum.initialize()
                araclar = await self._araclari_listele(oturum)
        except TimeoutError:
            await self._sessizce_kapat(yigin)
            return SunucuDurumu(
                sunucu.ad, False,
                hata=f"{self._cfg.baglanti_zaman_asimi_s:.0f} sn içinde yanıt vermedi",
            )
        except Exception as exc:  # noqa: BLE001 — tek sunucu açılışı düşürmemeli
            await self._sessizce_kapat(yigin)
            return SunucuDurumu(sunucu.ad, False, hata=f"{type(exc).__name__}: {exc}")

        if sunucu.yalnizca:
            bilinmeyen = set(sunucu.yalnizca) - {a.name for a in araclar}
            if bilinmeyen:
                log.warning("MCP '%s': yalnizca listesinde olmayan araçlar: %s",
                            sunucu.ad, sorted(bilinmeyen))
            araclar = [a for a in araclar if a.name in sunucu.yalnizca]

        kaydedilen: list[str] = []
        for arac in araclar:
            ad = arac_adi(sunucu.ad, arac.name)
            try:
                harici_arac_kaydet(
                    ad=ad,
                    risk=risk_belirle(sunucu, arac),
                    aciklama=self._aciklama(sunucu, arac),
                    sema=_sema_hazirla(arac.input_schema),
                    fn=self._cagirici(oturum, sunucu.ad, arac.name),
                )
            except ValueError as exc:
                log.warning("MCP '%s': %s atlandı (%s)", sunucu.ad, arac.name, exc)
                continue
            kaydedilen.append(ad)

        self._yiginlar.append(yigin)
        self._kayitli.extend(kaydedilen)
        return SunucuDurumu(sunucu.ad, True, araclar=kaydedilen)

    @staticmethod
    async def _araclari_listele(oturum: Any) -> list[Any]:
        araclar: list[Any] = []
        imlec = None
        while True:
            from mcp import types

            params = types.PaginatedRequestParams(cursor=imlec) if imlec else None
            sonuc = await oturum.list_tools(params=params)
            araclar.extend(sonuc.tools)
            imlec = sonuc.next_cursor
            if not imlec:
                return araclar

    @staticmethod
    def _aciklama(sunucu: McpSunucu, arac: Any) -> str:
        metin = (arac.description or arac.title or arac.name).strip()
        return f"[{sunucu.ad}] {metin}"[:_AZAMI_ACIKLAMA]

    def _cagirici(self, oturum: Any, sunucu_adi: str, arac_adi_: str):
        azami = self._cfg.azami_karakter

        async def cagir(**girdi: Any) -> str:
            sonuc = await oturum.call_tool(arac_adi_, girdi)
            metin, hata = sonucu_metne_cevir(sonuc)
            sarili = sarmala(f"mcp:{sunucu_adi}/{arac_adi_}", metin, azami_karakter=azami)
            if hata:
                return f"Araç hatası ({sunucu_adi}/{arac_adi_}):\n{sarili}"
            return sarili

        return cagir

    async def kapat(self) -> None:
        for ad in self._kayitli:
            kaydi_sil(ad)
        self._kayitli.clear()
        # Ters sırada kapat: son açılan ilk kapanır.
        while self._yiginlar:
            await self._sessizce_kapat(self._yiginlar.pop())

    @staticmethod
    async def _sessizce_kapat(yigin: AsyncExitStack) -> None:
        try:
            await yigin.aclose()
        except Exception:  # noqa: BLE001 — kapanışta hata kapanışı durdurmamalı
            log.debug("MCP bağlantısı kapatılırken hata", exc_info=True)
