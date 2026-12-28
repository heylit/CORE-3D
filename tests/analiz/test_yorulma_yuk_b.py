"""SPEC 68d — `parca_yorulmasi`'nın iki yük durumu (yuk_A, yuk_B) yolu ve hataları (OCCT + gmsh).

Testler yalnız specs/68d-yorulma.md metninden ve arayüzden yazıldı; fonksiyon gövdeleri okunmadı.
K7 (test_yorulma_parca.py) R yolunu ince ağda sınar; burada aynı delikli plaka kaba tet4 ağıyla
(h = 8, order = 1) kullanılır.
Beklenen değer sayı değil özdeşliktir, bu yüzden ağ inceliği sonucu etkilemez:
    S_a = (S_A − S_B)/2, S_m = (S_A + S_B)/2; çözüm yükle doğrusal: yuk_B = R·yuk_A  ⇔  S_B = R·S_A.
SPEC açık bırakır, burada varsayılan: `yuk_B = []` (None değil) yüksüz B durumudur, S_B = 0 ⇔ R = 0.
"""

from __future__ import annotations

import functools

import numpy as np
import pytest

from analiz.yorulma import Marin, Yorulma, parca_yorulmasi, yorulma
from core.model import ModelError
from tests.analiz.test_yorulma_parca import F_NOM, _plaka
from tests.analiz.yorulma_ref import celik

pytestmark = pytest.mark.occt

H_KABA, ORDER = 8.0, 1
MARIN = Marin(yuzey="islenmis")
F_A = (F_NOM, 0.0, 0.0)
DIZILER = ("sigma_a", "sigma_m", "n_f", "n_y", "N")


@functools.cache
def _parca():
    """(part, sol, sag): sol yüz mesnet, sağ yüz yük."""
    pytest.importorskip("gmsh")
    return _plaka()


def _kopru(**kw) -> Yorulma:
    part, sol, sag = _parca()
    girdi = {"marin": MARIN, "sabit": [sol], "yuk_A": [(sag, F_A)], "order": ORDER} | kw
    return parca_yorulmasi(part, H_KABA, celik(), **girdi)


def _ayni(y: Yorulma, ref: Yorulma) -> None:
    """Düğüm düğüm aynı sonuç (göreli 1e-7: iki ayrı doğrusal çözümün yuvarlaması)."""
    for ad in DIZILER:
        a, b = getattr(y, ad), getattr(ref, ad)
        olcek = np.abs(b[np.isfinite(b)]).max() if ad.startswith("sigma") else 0.0
        np.testing.assert_allclose(a, b, rtol=1e-7, atol=1e-9 * olcek, err_msg=ad)
    np.testing.assert_array_equal(y.dusuk_cevrim, ref.dusuk_cevrim)
    assert y.n_f_min == pytest.approx(ref.n_f_min, rel=1e-7)
    assert y.N_min == pytest.approx(ref.N_min, rel=1e-7)


def test_yuk_b_oranli_r_ile_ayni():
    """yuk_B = 0.1 · yuk_A ⇔ R = 0.1."""
    _, _, sag = _parca()
    _ayni(_kopru(yuk_B=[(sag, (0.1 * F_NOM, 0.0, 0.0))]), _kopru(R=0.1))


def test_yuk_b_ters_isaretli_r_eksi_1():
    """yuk_B = −yuk_A ⇔ R = −1: σ_m = 0, σ_a = σ_vM(S_A)."""
    _, _, sag = _parca()
    y = _kopru(yuk_B=[(sag, (-F_NOM, 0.0, 0.0))])
    np.testing.assert_allclose(y.sigma_m, 0.0, atol=1e-9 * y.sigma_a.max())
    np.testing.assert_allclose(y.sigma_a, _kopru(R=-1.0).sigma_a, rtol=1e-7)


def test_yuk_b_bos_liste_r_0():
    """yuk_B = [] yüksüz durumdur ⇔ R = 0 (σ_a = |σ_m|)."""
    y = _kopru(yuk_B=[])
    _ayni(y, _kopru(R=0.0))
    np.testing.assert_allclose(y.sigma_a, np.abs(y.sigma_m), rtol=1e-9)


def test_yuk_b_orantisiz_iki_cozumle_ayni():
    """
    yuk_B başka yönde (düzlem içi enine): sonuç, iki 67b `parca_dayanimi` çözümünün
    `yorulma(model, u_A, u_B)`'ye verilmesiyle aynıdır. Hiçbir R bu durumu veremez.
    """
    from analiz.dayanim import parca_dayanimi

    part, sol, sag = _parca()
    mat = celik()
    F_B = (0.0, 0.05 * F_NOM, 0.0)
    pm, u_A, _ = parca_dayanimi(part, H_KABA, mat, order=ORDER, sabit=[sol], kuvvet=[(sag, F_A)])
    pm_B, u_B, _ = parca_dayanimi(part, H_KABA, mat, order=ORDER, sabit=[sol], kuvvet=[(sag, F_B)])
    X, X_B = (np.array([n.xyz for n in p.model.nodes]) for p in (pm, pm_B))
    np.testing.assert_allclose(X_B, X, atol=1e-9)  # aynı parça ve h: aynı ağ
    ref = yorulma(pm.model, u_A, u_B, malzeme=mat, marin=MARIN)
    y = _kopru(yuk_B=[(sag, F_B)])
    _ayni(y, ref)
    np.testing.assert_allclose(y.konum, ref.konum, atol=1e-9)


# --- hatalar -----------------------------------------------------------------------------------


def test_hata_yuk_b_ve_r_birlikte():
    _, _, sag = _parca()
    with pytest.raises(ModelError):
        _kopru(yuk_B=[(sag, (0.1 * F_NOM, 0.0, 0.0))], R=0.1)


def test_hata_bos_yuk_b_ve_r_birlikte():
    """Boş liste de "verilmiş" sayılır (None değil)."""
    with pytest.raises(ModelError):
        _kopru(yuk_B=[], R=0.1)


@pytest.mark.parametrize(
    "kw",
    [{}, {"R": 1.0}, {"R": 0.1, "sabit": []}, {"R": 0.1, "yuk_A": []}],
    ids=["ikisi-de-yok", "R-1", "sabit-bos", "yuk-A-bos"],
)
def test_hatalar(kw):
    with pytest.raises(ModelError):
        _kopru(**kw)


def test_hata_yuk_b_bulunamayan_yuz():
    from geometry.part import FaceRef

    with pytest.raises(ModelError):
        _kopru(yuk_B=[(FaceRef("plaka", "yok"), F_A)])
