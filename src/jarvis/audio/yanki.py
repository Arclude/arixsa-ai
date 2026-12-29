"""Yankı bastırma düğümleri: var mı, yoksa yükle (docs/ses-yankisi.md).

Düğüm yoksa PulseAudio sessizce varsayılan mikrofona bağlanır; Arixsa hoparlörden
çıkan kendi sesini duyup sözünü keser. Bu yüzden ses döngüsü açılırken `yukle`,
söz kesmeden önce `eksik_dugum` çağrılır.
"""

from __future__ import annotations

import logging
import subprocess
import time

from ..config import AudioCfg

log = logging.getLogger("jarvis.audio.yanki")

# setup-echo-cancel.sh'in yazdığı ayarların aynısı.
_AEC = "webrtc.gain_control=false webrtc.extended_filter=true webrtc.noise_suppression=true"


def _pactl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["pactl", *args], capture_output=True, text=True, timeout=5, check=False
    )


def yukle(cfg: AudioCfg) -> str | None:
    """Düğümler yoksa yankı bastırmayı bu oturum için yükler; sudo gerekmez.

    Modül numarasını döndürür (`kaldir` ister); gerek yoksa ya da olmadıysa None.
    Mikrofon ve hoparlör akışları açılmadan ÖNCE çağrılmalı.
    """
    if not (cfg.pulse_source and cfg.pulse_sink) or eksik_dugum(cfg) is None:
        return None
    try:
        sonuc = _pactl(
            "load-module", "module-echo-cancel", "aec_method=webrtc",
            f"source_name={cfg.pulse_source}", f"sink_name={cfg.pulse_sink}",
            "use_master_format=1", f'aec_args="{_AEC}"',
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Yankı bastırma yüklenemedi: %s", exc)
        return None
    no = sonuc.stdout.strip()
    if sonuc.returncode != 0 or not no.isdecimal():
        log.warning("Yankı bastırma yüklenemedi: %s", sonuc.stderr.strip())
        return None
    son = time.monotonic() + 3
    while eksik_dugum(cfg):
        if time.monotonic() > son:
            log.warning("Yankı bastırma yüklendi ama düğümleri görünmedi")
            kaldir(no)
            return None
        time.sleep(0.1)
    log.info("Yankı bastırma yüklendi")
    return no


def kaldir(no: str) -> None:
    try:
        _pactl("unload-module", no)
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("Yankı bastırma kaldırılamadı: %s", exc)


def eksik_dugum(cfg: AudioCfg) -> str | None:
    """Ayardaki düğümlerden çalışmayan ilkinin adı; hepsi varsa None.

    Hoparlör düğümü de gerekir: bastırılacak ses oradan öğreniliyor. Liste
    okunamazsa düğüm yok sayılır; `OSError`/`SubprocessError` dışarı çıkmaz.
    """
    # Her hoparlör düğümü kaynak listesinde ".monitor" ekiyle görünür.
    gerekli = [cfg.pulse_source] if cfg.pulse_source else []
    if cfg.pulse_sink:
        gerekli.append(f"{cfg.pulse_sink}.monitor")
    if not gerekli:
        return None
    try:
        cikti = _pactl("list", "sources", "short").stdout
    except (OSError, subprocess.SubprocessError):
        cikti = ""
    adlar = {s[1] for satir in cikti.splitlines() if len(s := satir.split("\t")) > 1}
    return next((g.removesuffix(".monitor") for g in gerekli if g not in adlar), None)
