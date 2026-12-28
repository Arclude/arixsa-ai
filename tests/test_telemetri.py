"""Sistem telemetrisi ayrıştırıcıları: arayüzdeki sayılar gerçek olmalı."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6", reason="arayüz ekstrası kurulu değil")

from jarvis.ui.telemetri import ag_baytlari, bellek_orani, islemci_sayaclari, nvidia_ayristir


def test_islemci_sayaclari_bostayi_ve_iowaiti_toplar():
    stat = "cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 1 2 3 4\n"
    assert islemci_sayaclari(stat) == (850, 1000)


def test_bellek_orani_musait_bellegi_kullanir():
    meminfo = "MemTotal:       16000000 kB\nMemFree:  1000000 kB\nMemAvailable:    4000000 kB\n"
    oran, gb = bellek_orani(meminfo)
    assert oran == pytest.approx(75.0)
    assert gb == pytest.approx(12_000_000 / 1024 / 1024)


def test_ag_baytlari_loopbacki_atlar():
    netdev = (
        "Inter-|   Receive  |  Transmit\n"
        " face |bytes packets errs drop fifo frame compressed multicast|bytes ...\n"
        "    lo: 5000 1 0 0 0 0 0 0 5000 1 0 0 0 0 0 0\n"
        "wlan0: 1000 1 0 0 0 0 0 0 200 1 0 0 0 0 0 0\n"
    )
    assert ag_baytlari(netdev) == 1200


def test_nvidia_ayristir():
    assert nvidia_ayristir("6, 37, 3433, 6141\n") == pytest.approx((6.0, 37.0, 3433 / 6141 * 100))
    assert nvidia_ayristir("") is None
    assert nvidia_ayristir("[N/A], 37, 1, 2") is None
