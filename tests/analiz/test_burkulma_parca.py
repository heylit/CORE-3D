"""
SPEC 68a K8 — parça burkulması köprüsü `analiz.parca_burkulmasi` (gmsh + OCCT).

Testler yalnız specs/68a-burkulma.md ve 67b'nin yük / mesnet dilinden (specs/67-fem-genisletme.md)
yazıldı; gövde okunmadı. Kolon: 10 × 10 × 200, `alt` yüzü sabit, `ust` yüzüne p = P/A = 10 MPa basınç
(P = 1000 N). Euler: λ₁ = π² E I / (4 L² P) = 10.79488.
"""

from __future__ import annotations

import functools
import math

import numpy as np
import pytest

from core.model import ModelError
from tests.benchmarks.yuk_ag import SahteMalzeme

pytestmark = pytest.mark.occt

E = 210_000.0
B, L, P = 10.0, 200.0, 1000.0
LAM_1 = math.pi**2 * E * (B**4 / 12.0) / (4 * L**2) / P
H = 5.0  # kesitte 2 eleman


def parca_burkulmasi(*args, **kw):
    """`analiz.parca_burkulmasi`; henüz yoksa "uygulanmamış" (kök conftest.py kuralı)."""
    pytest.importorskip("gmsh")
    pytest.importorskip("build123d")
    try:
        from analiz import parca_burkulmasi as islev
    except ImportError:
        raise NotImplementedError("SPEC 68a aşama 2: analiz.parca_burkulmasi henüz yok") from None
    return islev(*args, **kw)


def _r(ad: str):
    from geometry.part import FaceRef

    return FaceRef("kolon", ad)


def _kolon():
    """[0, B] × [0, B] × [0, L] kutu; FaceRef("kolon", "alt") z = 0, ("kolon", "ust") z = L yüzü."""
    pytest.importorskip("build123d")
    from build123d import Align, Box

    from geometry.part import FaceRef, Part

    sekil = Box(B, B, L, align=(Align.MIN, Align.MIN, Align.MIN))
    adlar = {}
    for f in Part(sekil).planar_faces():
        if abs(f.normal[2]) > 0.5:
            adlar[FaceRef("kolon", "ust" if f.normal[2] > 0 else "alt")] = (f.index,)
    return Part(sekil, name="kolon", names=adlar)


@functools.cache
def _basincli():
    part = _kolon()
    pm, r = parca_burkulmasi(part, H, SahteMalzeme(), sabit=[_r("alt")], basinc=[(_r("ust"), P / B**2)])
    return part, pm, r


def test_basinc_lambda1_euler():
    """K8: gmsh ağında λ₁ = 10.79488 (%2)."""
    _, _, r = _basincli()
    assert LAM_1 == pytest.approx(10.79488, abs=1e-5)
    assert r.lam[0] == pytest.approx(LAM_1, rel=0.02)


def test_varsayilan_ag_ve_sonuc_bicimi():
    """Varsayılan order = 2 (tet10) ve n_modes = 4; mesnet `alt`'ın bütün düğümlerinde, ΣF = −P."""
    part, pm, r = _basincli()
    m = pm.model
    assert {e.type for e in m.elements} == {"tet10"}
    assert r.lam.shape == (4,)
    assert r.modes.shape == (m.n_dof, 4)
    assert r.u0.shape == (m.n_dof,)
    tutulu = {(bc.node, bc.dof) for bc in m.bcs}
    assert tutulu == {(n, d) for n in pm.nodes(part, _r("alt")) for d in ("ux", "uy", "uz")}
    toplam = {d: sum(ld.value for ld in m.loads if ld.dof == d) for d in ("ux", "uy", "uz")}
    assert toplam["uz"] == pytest.approx(-P, rel=1e-9)
    assert abs(toplam["ux"]) < 1e-6 and abs(toplam["uy"]) < 1e-6


def test_kuvvet_basincla_ayni():
    """`ust` yüzüne toplam (0, 0, −1000) N, 10 MPa basınçla aynı yüktür: λ'lar aynı."""
    _, _, r = _basincli()
    _, r2 = parca_burkulmasi(
        _kolon(), H, SahteMalzeme(), sabit=[_r("alt")], kuvvet=[(_r("ust"), (0.0, 0.0, -P))]
    )
    np.testing.assert_allclose(r2.lam, r.lam, rtol=1e-6)


def test_basinc_ve_kuvvet_toplanir():
    """5 MPa basınç + 500 N kuvvet = 1000 N: referans yük ikisinin toplamıdır; n_modes iletilir."""
    _, _, r = _basincli()
    _, r2 = parca_burkulmasi(
        _kolon(),
        H,
        SahteMalzeme(),
        sabit=[_r("alt")],
        basinc=[(_r("ust"), P / B**2 / 2)],
        kuvvet=[(_r("ust"), (0.0, 0.0, -P / 2))],
        n_modes=2,
    )
    assert r2.lam.shape == (2,)
    np.testing.assert_allclose(r2.lam, r.lam[:2], rtol=1e-6)


def test_order1_yukaridan():
    """order = 1 tet4 ağı verir; tet4 eğilmede fazla rijittir, λ₁ Euler değerinin üstündedir (K3)."""
    pm, r = parca_burkulmasi(
        _kolon(), H, SahteMalzeme(), order=1, sabit=[_r("alt")], basinc=[(_r("ust"), P / B**2)], n_modes=1
    )
    assert {e.type for e in pm.model.elements} == {"tet4"}
    assert r.lam[0] > LAM_1


def test_cekmede_negatif():
    """Negatif basınç (çekme): λ₁ = −10.79488 (%2); atılmaz, raporlanır (K5)."""
    _, r = parca_burkulmasi(
        _kolon(), H, SahteMalzeme(), sabit=[_r("alt")], basinc=[(_r("ust"), -P / B**2)], n_modes=2
    )
    assert np.all(r.lam < 0.0)
    assert r.lam[0] == pytest.approx(-LAM_1, rel=0.02)


@pytest.mark.parametrize(
    "sabit, basinc, n_modes",
    [
        (["alt"], [], 1),  # yük yok
        ([], [("ust", 10.0)], 1),  # mesnet yok
        (["yok"], [("ust", 10.0)], 1),  # bulunamayan mesnet yüzü
        (["alt"], [("yok", 10.0)], 1),  # bulunamayan yük yüzü
        (["alt"], [("ust", 10.0)], 0),  # geçersiz mod sayısı
    ],
    ids=["yuk-yok", "mesnet-yok", "sabit-ref-yok", "basinc-ref-yok", "n-modes-0"],
)
def test_hatalar(sabit, basinc, n_modes):
    with pytest.raises(ModelError):
        parca_burkulmasi(
            _kolon(),
            H,
            SahteMalzeme(),
            sabit=[_r(a) for a in sabit],
            basinc=[(_r(a), p) for a, p in basinc],
            n_modes=n_modes,
        )
