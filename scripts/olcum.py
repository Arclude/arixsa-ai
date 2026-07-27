#!/usr/bin/env python3
"""Sesli hattın parçalarını tek tek, tekrarlanabilir biçimde ölçer.

Neden ayrı bir betik: canlı turun `⏱ TUR` satırı toplamı veriyor ama model
karşılaştırması yaptırmıyor. Burada aynı kayıt farklı Whisper profillerinden
geçirilip yan yana konur.

**Ölçüm gerçek mikrofon kaydıyla yapılmalı.** Piper'ın ürettiği tertemiz ses
`base` modelini yeterli göstermişti; gerçek mikrofonda saçmalıyor
(docs/kararlar.md K-018). Önce `kaydet` ile konuş, sonra o kaydı ölç.

    uv run python scripts/olcum.py kaydet --sure 6 -o /tmp/komut.wav
    uv run python scripts/olcum.py stt /tmp/komut.wav \
        --profil small/cpu/int8 --profil large-v3-turbo/cuda/float16
    uv run python scripts/olcum.py tts "Saat on beş otuz."
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from jarvis.config import load_config  # noqa: E402

HIZ = 16000  # openWakeWord ve whisper bu hızı bekliyor


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #


def wav_oku(yol: Path) -> np.ndarray:
    with wave.open(str(yol), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise SystemExit(f"{yol}: 16-bit mono bekleniyor")
        ses = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        kaynak_hiz = w.getframerate()

    if kaynak_hiz != HIZ:
        # Doğrusal örnekleme; hız ölçümü için yeterli. DOĞRULUK ölçümünde
        # kullanma — `kaydet` ile doğrudan 16kHz kaydet.
        print(f"  ! {kaynak_hiz}Hz → {HIZ}Hz yeniden örneklendi (doğruluk ölçümü için uygun değil)")
        hedef_n = int(len(ses) * HIZ / kaynak_hiz)
        ses = np.interp(
            np.linspace(0, len(ses) - 1, hedef_n),
            np.arange(len(ses)),
            ses.astype(np.float32),
        ).astype(np.int16)
    return ses


def wav_yaz(yol: Path, ses: np.ndarray, hiz: int = HIZ) -> None:
    with wave.open(str(yol), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(hiz)
        w.writeframes(ses.astype(np.int16).tobytes())


def tablo(basliklar: list[str], satirlar: list[list[str]]) -> None:
    genislik = [
        max(len(b), *(len(s[i]) for s in satirlar)) if satirlar else len(b)
        for i, b in enumerate(basliklar)
    ]
    ayrac = "  "
    print()
    print(ayrac.join(b.ljust(genislik[i]) for i, b in enumerate(basliklar)))
    print(ayrac.join("─" * g for g in genislik))
    for s in satirlar:
        print(ayrac.join(s[i].ljust(genislik[i]) for i in range(len(basliklar))))
    print()


# --------------------------------------------------------------------------- #
# kaydet
# --------------------------------------------------------------------------- #


def komut_kaydet(args: argparse.Namespace) -> int:
    import sounddevice as sd

    cfg = load_config()
    cihaz = cfg.audio.input_device or None
    print(f"{args.sure} saniye konuş… (cihaz: {cihaz or 'varsayılan'})")
    for geri in (3, 2, 1):
        print(f"  {geri}…", flush=True)
        time.sleep(1)
    print("  KAYIT", flush=True)
    ses = sd.rec(int(args.sure * HIZ), samplerate=HIZ, channels=1, dtype="int16",
                 device=cihaz)
    sd.wait()
    wav_yaz(Path(args.cikti), ses.flatten())
    tepe = int(np.abs(ses).max())
    print(f"  bitti → {args.cikti}  (tepe genlik {tepe}/32767)")
    if tepe < 2000:
        print("  ! Sinyal çok zayıf — mikrofon kazancını yükselt (wpctl set-volume)")
    return 0


# --------------------------------------------------------------------------- #
# stt
# --------------------------------------------------------------------------- #


@dataclass
class Profil:
    model: str
    cihaz: str
    hesap: str

    @classmethod
    def ayristir(cls, ham: str) -> Profil:
        parcalar = ham.split("/")
        if len(parcalar) != 3:
            raise SystemExit(f"Profil biçimi: model/cihaz/hesap (verilen: {ham!r})")
        return cls(*parcalar)

    def __str__(self) -> str:
        return f"{self.model}/{self.cihaz}/{self.hesap}"


async def _stt_olc(cfg, ses: np.ndarray, profil: Profil, tekrar: int) -> list[str]:
    from jarvis.stt.yerel import YerelModel, YerelStream

    stt_cfg = cfg.stt.model_copy(
        update={
            "provider": "yerel",
            "yerel_model": profil.model,
            "yerel_cihaz": profil.cihaz,
            "yerel_hesap_tipi": profil.hesap,
        }
    )
    # Önbellek yalnızca model adına bakıyor; cihaz/hesap değişince bırakılmalı.
    YerelModel.sifirla()

    t0 = time.perf_counter()
    try:
        YerelModel.hazirla(stt_cfg)
    except Exception as exc:  # noqa: BLE001
        return [str(profil), "—", "—", f"YÜKLENEMEDİ: {exc}"[:70]]
    yukleme = (time.perf_counter() - t0) * 1000

    sureler: list[float] = []
    metin = ""
    for _ in range(tekrar):
        async with YerelStream(stt_cfg, cfg.audio) as stt:
            await stt.send_raw(ses.tobytes())
            t0 = time.perf_counter()
            metin = await stt.finish()
            sureler.append((time.perf_counter() - t0) * 1000)

    en_iyi = min(sureler)
    ortalama = sum(sureler) / len(sureler)
    return [
        str(profil),
        f"{yukleme:.0f}",
        f"{en_iyi:.0f} / {ortalama:.0f}",
        metin or "(boş)",
    ]


def komut_stt(args: argparse.Namespace) -> int:
    cfg = load_config()
    ses = wav_oku(Path(args.wav))
    sure_s = len(ses) / HIZ
    profiller = [Profil.ayristir(p) for p in args.profil] or [
        Profil(cfg.stt.yerel_model, cfg.stt.yerel_cihaz, cfg.stt.yerel_hesap_tipi)
    ]

    print(f"\nKayıt: {args.wav}  ({sure_s:.1f} sn, tepe {int(np.abs(ses).max())})")
    print(f"beam={cfg.stt.yerel_beam}  vad_filtre={cfg.stt.yerel_vad_filtre}  "
          f"tekrar={args.tekrar}")

    satirlar = []
    for profil in profiller:
        print(f"  … {profil}", flush=True)
        satirlar.append(asyncio.run(_stt_olc(cfg, ses, profil, args.tekrar)))

    tablo(["profil", "yükleme ms", "çözümleme ms (en iyi/ort)", "metin"], satirlar)
    print(f"Gerçek zaman katsayısı için: {sure_s:.1f} sn ses.")
    return 0


# --------------------------------------------------------------------------- #
# tts
# --------------------------------------------------------------------------- #


async def _tts_olc(cfg, cumleler: list[str], tekrar: int) -> list[list[str]]:
    from jarvis.tts import tts_olustur

    tts = tts_olustur(cfg)
    hiz = cfg.tts.sample_rate

    # İlk çağrı modeli yüklüyor; ayrı ölç, ortalamayı kirletmesin.
    t0 = time.perf_counter()
    await tts.synthesize("Merhaba.")
    print(f"  ilk çağrı (model yükleme dahil): {(time.perf_counter() - t0) * 1000:.0f} ms")

    satirlar = []
    for cumle in cumleler:
        sureler = []
        ses_ms = 0.0
        for _ in range(tekrar):
            t0 = time.perf_counter()
            pcm = await tts.synthesize(cumle)
            sureler.append((time.perf_counter() - t0) * 1000)
            ses_ms = len(pcm) / 2 / hiz * 1000
        en_iyi = min(sureler)
        satirlar.append([
            cumle[:44],
            f"{en_iyi:.0f}",
            f"{ses_ms:.0f}",
            f"{ses_ms / en_iyi:.1f}×" if en_iyi else "—",
        ])
    await tts.aclose()
    return satirlar


def komut_tts(args: argparse.Namespace) -> int:
    cfg = load_config()
    cumleler = args.cumle or [
        "Tamam.",
        "Saat on beş otuz.",
        "İstanbul'da hava on sekiz derece, parçalı bulutlu.",
        "Spotify'da müziği başlattım, şimdi çalıyor.",
    ]
    print(f"\nTTS sağlayıcı: {cfg.tts.provider}  ({cfg.tts.sample_rate} Hz)")
    satirlar = asyncio.run(_tts_olc(cfg, cumleler, args.tekrar))
    tablo(["cümle", "üretim ms", "ses ms", "gerçek zaman"], satirlar)
    print("Üretim süresi = ilk sesin çıkabileceği en erken an (akış yoksa).")
    return 0


# --------------------------------------------------------------------------- #


def main() -> int:
    ap = argparse.ArgumentParser(description="JARVIS sesli hat ölçümü")
    alt = ap.add_subparsers(dest="komut", required=True)

    k = alt.add_parser("kaydet", help="mikrofondan ölçüm kaydı al")
    k.add_argument("--sure", type=float, default=6.0, help="saniye (varsayılan 6)")
    k.add_argument("-o", "--cikti", default="/tmp/jarvis-olcum.wav")
    k.set_defaults(func=komut_kaydet)

    s = alt.add_parser("stt", help="kaydı farklı whisper profilleriyle çözümle")
    s.add_argument("wav")
    s.add_argument("--profil", action="append", default=[],
                   metavar="MODEL/CİHAZ/HESAP",
                   help="örn. small/cpu/int8 · large-v3-turbo/cuda/float16")
    s.add_argument("--tekrar", type=int, default=2)
    s.set_defaults(func=komut_stt)

    t = alt.add_parser("tts", help="seslendirme süresi ve gerçek zaman katsayısı")
    t.add_argument("cumle", nargs="*")
    t.add_argument("--tekrar", type=int, default=2)
    t.set_defaults(func=komut_tts)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
