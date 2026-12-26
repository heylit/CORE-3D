"""
SPEC 68a doğrusal burkulma benchmark'ları, tet10 aşaması (specs/68a-burkulma.md, K3, K4, K5).

Testler yalnız SPEC metninden ve arayüzden yazıldı; core/burkulma.py gövdesi okunmadı.

Konsol: 10 × 10 × 200 mm kare kesit (eksen z), alt yüz (z = 0) tam tutulu, üst yüze toplam
P = 1000 N düzgün basma; k = 2 Kuhn ağı (2 × 2 × 40 × 6 tet10).
    Euler ankastre–serbest: P_n = (2n − 1)² π² E I / (4 L²), I = b⁴/12 → P_1 = 10 794.88 N, P_2 = 9 P_1.
    Birinci mod: w(z) = 1 − cos(π z / 2L).
Kaynak: Timoshenko–Gere, Theory of Elastic Stability, Bölüm 2.
"""

from __future__ import annotations

import functools
import math

import numpy as np
import pytest

from core.assembly import assemble_K, assemble_Kg
from core.burkulma import BucklingResult, buckling
from core.elements import tet10
from core.model import BC, Material, Model
from core.solver import solve
from tests.benchmarks.tet10_ag import kutu_agi10, yuzey_cekmesi10
from tests.benchmarks.tet_ag import yuz_dugumleri

E, NU = 210_000.0, 0.3
B, L, P = 10.0, 200.0, 1000.0
P_CR = math.pi**2 * E * (B**4 / 12.0) / (4 * L**2)
K_AG = 2


def konsol_modeli(basma: bool = True) -> Model:
    m = kutu_agi10(B, B, L, K_AG, K_AG, 20 * K_AG, Material("celik", E, NU), name="burkulma10")
    for n in yuz_dugumleri(m, 2, 0.0):
        m.bcs.extend(BC(n, d) for d in ("ux", "uy", "uz"))
    t = -P / B**2 if basma else P / B**2
    m.loads = yuzey_cekmesi10(m, 2, L, (0.0, 0.0, t))
    return m


@functools.cache
def konsol(basma: bool = True) -> tuple[Model, BucklingResult]:
    if not hasattr(tet10, "kg"):  # kök conftest.py: kod gelene kadar "uygulanmamış"
        raise NotImplementedError("SPEC 68a aşama 2: tet10.kg henüz yok")
    m = konsol_modeli(basma)
    return m, buckling(m, 4)


def tutulu_maske(m: Model) -> np.ndarray:
    maske = np.zeros(m.n_dof, dtype=bool)
    for bc in m.bcs:
        maske[m.dof_index(bc.node, bc.dof)] = True
    return maske


# --- K3 ------------------------------------------------------------------------------------


def test_yuk_toplami():
    """Testin kendi yükü: üst yüzde toplam −1000 N (modelin tabanı)."""
    assert sum(ld.value for ld in konsol_modeli().loads) == pytest.approx(-P, rel=1e-12)


def test_konsol_lambda1_euler():
    """λ₁ P = P_cr = 10 794.88 N (%1)."""
    _, r = konsol()
    assert P_CR == pytest.approx(10_794.88, abs=0.01)
    assert r.lam[0] * P == pytest.approx(P_CR, rel=0.01)


def test_konsol_kare_kesit_cift_mod():
    """Kare kesit: λ₁ ≈ λ₂ (göreli fark < 1e-3)."""
    _, r = konsol()
    assert abs(r.lam[1] - r.lam[0]) < 1e-3 * abs(r.lam[0])


def test_konsol_ikinci_mod_cifti():
    """P_2 / P_1 = 9 (%3)."""
    _, r = konsol()
    assert r.lam[2] / r.lam[0] == pytest.approx(9.0, rel=0.03)


def test_konsol_sonuc_bicimi():
    """lam (4,) |λ| artan, basmada pozitif; modes (n_dof, 4), max |φ| = 1, tutulu DOF'larda 0."""
    m, r = konsol()
    assert r.lam.shape == (4,)
    assert r.modes.shape == (m.n_dof, 4)
    assert np.all(np.isfinite(r.lam)) and np.all(np.isfinite(r.modes))
    assert np.all(np.diff(np.abs(r.lam)) >= 0.0)
    assert np.all(r.lam > 0.0)
    np.testing.assert_allclose(np.abs(r.modes).max(axis=0), 1.0, rtol=1e-12)
    assert np.all(r.modes[tutulu_maske(m)] == 0.0)


def test_konsol_u0_statik_cozum():
    m, r = konsol()
    u = solve(m).u
    np.testing.assert_allclose(r.u0, u, rtol=0, atol=1e-10 * np.abs(u).max())


def test_konsol_ozdeger_artigi():
    """(K + λ Kg(σ0)) φ = 0; σ0 Gauss noktası başına (4, 6) = tet10.stress_gauss(u0), ortalama değil."""
    m, r = konsol()
    sigma0 = {e.id: tet10.stress_gauss(e, m, r.u0) for e in m.elements}
    f = np.flatnonzero(~tutulu_maske(m))
    K = assemble_K(m)[f][:, f]
    Kg = assemble_Kg(m, sigma0)[f][:, f]
    for i, lam in enumerate(r.lam):
        phi = r.modes[f, i]
        Kphi = K @ phi
        assert np.linalg.norm(Kphi + lam * (Kg @ phi)) <= 1e-6 * np.linalg.norm(Kphi)


# --- K4: mod şekli -----------------------------------------------------------------------------


@pytest.mark.parametrize("i", [0, 1])
def test_konsol_mod_sekli(i):
    """
    Kesit merkezi (x = y = b/2) düğümlerinde enine yer değiştirme, uçtaki enine yön boyunca ve uçta 1'e
    normlanmış: w(z) = 1 − cos(π z / 2L), farkın RMS'i < 0.02. Kare kesitte eğilme düzlemi keyfî olduğu
    için yön uçtan alınır; i = 1 eş modun da aynı şekli taşıdığını denetler.
    """
    m, r = konsol()
    eksen = sorted(
        (n for n in m.nodes if abs(n.x - B / 2) < 1e-9 and abs(n.y - B / 2) < 1e-9), key=lambda n: n.z
    )
    assert len(eksen) >= 20 * K_AG + 1
    assert eksen[0].z == 0.0 and eksen[-1].z == pytest.approx(L)
    z = np.array([n.z for n in eksen])
    phi = r.modes[:, i]
    U = np.array([[phi[m.dof_index(n.id, d)] for d in ("ux", "uy")] for n in eksen])
    w = U @ U[-1] / (U[-1] @ U[-1])
    fark = w - (1.0 - np.cos(math.pi * z / (2 * L)))
    assert math.sqrt(np.mean(fark**2)) < 0.02


# --- K5: işaret -------------------------------------------------------------------------------


def test_cekmede_lambda_negatif():
    """Yük çekmeye çevrilince bütün λ < 0 ve λ₁ = −P_cr/P (%1); atılmaz, raporlanır."""
    _, r = konsol(basma=False)
    assert r.lam.shape == (4,)
    assert np.all(r.lam < 0.0)
    assert r.lam[0] == pytest.approx(-P_CR / P, rel=0.01)


def test_cekme_basma_simetrisi():
    """σ0 doğrusal: λ_çekme = −λ_basma (göreli 1e-6)."""
    np.testing.assert_allclose(konsol(basma=False)[1].lam, -konsol()[1].lam, rtol=1e-6)
