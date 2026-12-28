"""SPEC 71 K7 — Kienzle bağlantısı: K_t = kc11 · h_m^(−mc).

Testler yalnız SPEC 71 metninden ve iskelet arayüzünden (522df81) yazıldı; cam/chatter.py gövdeleri okunmadı.

Ortalama talaş kalınlığı (SPEC 71 "Kesme katsayıları"):
    h_m = fz / (φ_ex − φ_st) · (cos φ_st − cos φ_ex)
Yarım daldırma (ae = D/2), Altintas kuralıyla açılar:
- karşı yön: φ_st = 0, φ_ex = acos(1 − 2ae/D) = π/2 → cos 0 − cos(π/2) = 1, aralık π/2
- aynı yön:  φ_st = acos(2ae/D − 1) = π/2, φ_ex = π → cos(π/2) − cos π = 1, aralık π/2
İkisinde de h_m = fz / (π/2) = 2 fz / π. kc11 = 1700, mc = 0.25, fz = 0.1 için
    K_t = 1700 · (0.2/π)^(−0.25) ≈ 3384.38 N/mm².
`malzeme` ördek tiplemeli (kc11, mc öznitelikleri): cam.kuvvet.KienzleMaterial ve sade bir nesne denenir.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest

from cam.chatter import kesme_katsayisi, lob_freze
from cam.frf import TakimFRF, frf_modal
from cam.kuvvet import KienzleMaterial
from cam.model import CamError, Tool, ToolKind

KC11, MC, FZ = 1700.0, 0.25, 0.1
D, NZ = 10.0, 4
AE = D / 2
H_M = 2.0 * FZ / math.pi
KT_BEKLENEN = KC11 * H_M ** (-MC)
ACILAR = {"karsi": (0.0, math.pi / 2), "ayni": (math.pi / 2, math.pi)}
N_ARALIK = (3000.0, 30000.0)

# Kod yokken iskelet NotImplementedError verir; kod gelince bu işaret ayrı bir commit'le kaldırılır.
HATA = pytest.mark.xfail(strict=True, reason="SPEC 71 K7 henüz uygulanmadı (kesme_katsayisi iskelet)")


def malzemeler():
    return [
        pytest.param(KienzleMaterial(name="deneme-celik", kc11=KC11, mc=MC), id="KienzleMaterial"),
        pytest.param(SimpleNamespace(kc11=KC11, mc=MC), id="ordek"),
    ]


def takim() -> Tool:
    return Tool(id=1, name="freze10", kind=ToolKind.FLAT, D=D, flute_length=30.0, flutes=NZ)


def frf() -> TakimFRF:
    f = np.linspace(700.0, 950.0, 5001)
    g = frf_modal([(800.0, 0.03, 2.0e4)], f)
    return TakimFRF(xx=g, yy=g)


def test_beklenen_deger_elle():
    """Referansın kendisi: h_m formülü yarım daldırmada 2fz/π verir (test içi tutarlılık)."""
    for phi_st, phi_ex in ACILAR.values():
        h_m = FZ / (phi_ex - phi_st) * (math.cos(phi_st) - math.cos(phi_ex))
        assert h_m == pytest.approx(H_M, rel=1e-15)
    assert KT_BEKLENEN == pytest.approx(3384.378, rel=1e-6)


@HATA
@pytest.mark.parametrize("malzeme", malzemeler())
@pytest.mark.parametrize("yon", ["karsi", "ayni"])
def test_kesme_katsayisi_yarim_daldirma(malzeme, yon):
    phi_st, phi_ex = ACILAR[yon]
    K_t = kesme_katsayisi(malzeme, FZ, phi_st, phi_ex)
    assert math.isfinite(K_t)
    assert K_t == pytest.approx(KT_BEKLENEN, rel=1e-12, abs=0.0)


@HATA
@pytest.mark.parametrize("malzeme", malzemeler())
@pytest.mark.parametrize("yon", ["karsi", "ayni"])
def test_lob_freze_malzemeden_K_t(malzeme, yon):
    """K_t verilmeyince lob_freze malzeme + fz ile Kienzle'den hesaplar; K_r verilmeyince varsayılan."""
    lob = lob_freze(frf(), takim(), ae=AE, yon=yon, n_aralik=N_ARALIK, fz=FZ, malzeme=malzeme)
    assert lob.K_t == pytest.approx(KT_BEKLENEN, rel=1e-12, abs=0.0)
    assert lob.varsayilan_Kr is True


@HATA
@pytest.mark.parametrize("eksik", [{"kc11": None, "mc": MC}, {"kc11": KC11, "mc": None}])
def test_kienzle_verisi_eksik_hata(eksik):
    """kc11 / mc yoksa sessiz varsayılan yok: CamError."""
    malzeme = SimpleNamespace(**eksik)
    with pytest.raises(CamError):
        kesme_katsayisi(malzeme, FZ, 0.0, math.pi / 2)
    with pytest.raises(CamError):
        lob_freze(frf(), takim(), ae=AE, yon="karsi", n_aralik=N_ARALIK, fz=FZ, malzeme=malzeme)
