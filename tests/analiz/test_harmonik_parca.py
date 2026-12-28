"""
SPEC 68c K6 — parça harmonik tepki köprüsü (gmsh + OCCT).

Testler yalnız specs/68c-harmonik-tepki.md ve 67b'nin yük / mesnet dilinden yazıldı; köprü gövdesi okunmadı.

Varsayılan arayüz (SPEC 68c Arayüz bölümü köprüyü adlandırmaz; 68a `parca_burkulmasi` ile aynı kalıp):
    analiz.parca_harmonik(part, h, malzeme, *, order=2, sabit, kuvvet, f, zeta, n_modes, residual=True)
        -> (PartMesh, core.harmonik.FRF)
`sabit`: FaceRef listesi (üç DOF tutulur); `kuvvet`: (FaceRef, (Fx, Fy, Fz)) [N], yüze düzgün dağıtılır.

Örnek: 10 × 10 × 100 konsol, `alt` (z = 0) sabit, `ust` (z = L) yüzüne Fx = 100 N, ζ = 0.01.
Beklenen davranış (K1 / K2 parçada):
- f = 1e-6 Hz'de U, aynı ağın statik çözümüne (core.solver.solve(pm.model)) göreli 1e-9 içinde eşit.
- residual=False ve 2 modla statik sınır farkı > 1e-3 (kalıntı düzeltmesi işe yarıyor).
- Uç düğümünde ux fazı f₁'in (core.modal, aynı ağ) altında ≈ 0°, üstünde ≈ ±180°. Tek mod yaklaşımıyla
  r = f/f₁ için faz = atan2(2ζr, 1 − r²): r = 0.5 → 0.76°, r = 1.3 → 178.3°; sınırlar 5° ve 170°.
  Uç ucu–uç FRF'sinin ilk antirezonansı ≈ 4.4 f₁'dedir (ankastre–mafsallı / ankastre–serbest frekans oranı),
  yani 1.3 f₁ rezonans ile antirezonans arasındadır.
"""

from __future__ import annotations

import functools

import numpy as np
import pytest

from core.model import ModelError
from tests.benchmarks.yuk_ag import SahteMalzeme

B, L = 10.0, 100.0
H = 5.0
FX = 100.0
ZETA = 0.01
N_MODES = 6

pytestmark = [
    pytest.mark.occt,
    pytest.mark.xfail(strict=True, reason="SPEC 68c K6: analiz.parca_harmonik henüz yok"),
]


def parca_harmonik(*args, **kw):
    """`analiz.parca_harmonik`; henüz yoksa NotImplementedError."""
    pytest.importorskip("gmsh")
    pytest.importorskip("build123d")
    try:
        from analiz import parca_harmonik as islev
    except ImportError:
        raise NotImplementedError("SPEC 68c K6: analiz.parca_harmonik henüz yok") from None
    return islev(*args, **kw)


def _r(ad: str):
    from geometry.part import FaceRef

    return FaceRef("konsol", ad)


@functools.cache
def _konsol():
    """[0, B] × [0, B] × [0, L] kutu; ("konsol", "alt") z = 0, ("konsol", "ust") z = L yüzü."""
    pytest.importorskip("build123d")
    from build123d import Align, Box

    from geometry.part import FaceRef, Part

    sekil = Box(B, B, L, align=(Align.MIN, Align.MIN, Align.MIN))
    adlar = {}
    for f in Part(sekil).planar_faces():
        if abs(f.normal[2]) > 0.5:
            adlar[FaceRef("konsol", "ust" if f.normal[2] > 0 else "alt")] = (f.index,)
    return Part(sekil, name="konsol", names=adlar)


def _coz(f, **kw):
    ayar = {"zeta": ZETA, "n_modes": N_MODES, **kw}
    return parca_harmonik(
        _konsol(), H, SahteMalzeme(), sabit=[_r("alt")], kuvvet=[(_r("ust"), (FX, 0.0, 0.0))], f=f, **ayar
    )


@functools.cache
def _statik():
    from core.solver import solve

    pm, _ = _coz([1e-6])
    return pm, solve(pm.model).u


@functools.cache
def _f1() -> float:
    from core.modal import modal

    pm, _ = _statik()
    return float(modal(pm.model, 1).f[0])


def _uc_dugumu(model) -> int:
    """z = L yüzünde kesit merkezine en yakın düğüm."""
    xyz = np.array([[n.x, n.y, n.z] for n in model.nodes])
    ust = np.flatnonzero(np.abs(xyz[:, 2] - L) < 1e-6)
    d = np.hypot(xyz[ust, 0] - B / 2, xyz[ust, 1] - B / 2)
    return model.nodes[int(ust[np.argmin(d)])].id


def test_statik_sinir_kalintili():
    """K6 / K1: f = 1e-6 Hz, residual=True → statik çözüm (göreli 1e-9)."""
    pm, u = _statik()
    _, frf = _coz([1e-6])
    U = np.asarray(frf.U)
    assert U.shape == (1, u.size)
    assert np.linalg.norm(u) > 0
    assert np.linalg.norm(U[0] - u) <= 1e-9 * np.linalg.norm(u)


def test_statik_sinir_kalintisiz_fark():
    """K6 / K1: residual=False ve 2 modla statik sınır farkı > 1e-3 (düzeltme gerekli)."""
    _, u = _statik()
    _, frf = _coz([1e-6], n_modes=2, residual=False)
    fark = np.linalg.norm(np.asarray(frf.U)[0] - u) / np.linalg.norm(u)
    assert fark > 1e-3


def test_faz_donmesi_ilk_oz_frekans():
    """K6 / K2: uç ux fazı f₁'in altında ≈ 0°, üstünde ≈ ±180°; altta genlik statikten büyük."""
    from core.solver import solve

    f1 = _f1()
    assert f1 > 0
    pm2, frf = _coz([0.5 * f1, 1.3 * f1])
    n = _uc_dugumu(pm2.model)
    faz = np.asarray(frf.faz(pm2.model, n, "ux"))
    genlik = np.asarray(frf.genlik(pm2.model, n, "ux"))
    assert abs(faz[0]) < 5.0, faz
    assert abs(faz[1]) > 170.0, faz
    u_uc = abs(solve(pm2.model).u[pm2.model.dof_index(n, "ux")])
    assert genlik[0] > u_uc  # tek mod: 1/(1 − 0.25) ≈ 1.33 kat


def test_yuk_yok_hata():
    """Yük yok → ModelError (K7 dilinde)."""
    with pytest.raises(ModelError):
        parca_harmonik(
            _konsol(), H, SahteMalzeme(), sabit=[_r("alt")], kuvvet=[], f=[10.0], zeta=ZETA, n_modes=2
        )
