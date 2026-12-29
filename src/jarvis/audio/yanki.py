"""Yankı bastırma düğümleri çalışıyor mu? (docs/ses-yankisi.md)

Düğüm yoksa PulseAudio sessizce varsayılan mikrofona bağlanır; Arixsa hoparlörden
çıkan kendi sesini duyup sözünü keser. Söz kesme bu yüzden önce buraya sorar.
"""

from __future__ import annotations

import subprocess

from ..config import AudioCfg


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
        cikti = subprocess.run(
            ["pactl", "list", "sources", "short"],
            capture_output=True, text=True, timeout=5, check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        cikti = ""
    adlar = {s[1] for satir in cikti.splitlines() if len(s := satir.split("\t")) > 1}
    return next((g.removesuffix(".monitor") for g in gerekli if g not in adlar), None)
