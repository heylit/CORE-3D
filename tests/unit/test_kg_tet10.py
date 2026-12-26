"""
SPEC 68a geometrik rijitlik testleri, tet10 aşaması (specs/68a-burkulma.md, K1 ve K2'nin tet10 karşılığı).

Testler yalnız SPEC metninden ve arayüzden yazıldı; kg / assemble_Kg gövdeleri okunmadı. Beklenen
matrisler testlerin kendi araçlarıyla (tests/benchmarks/tet10_ag.py) kurulur.

Teori: Kg_e = Σ_g w_g det J_g G_gᵀ diag(S_g, S_g, S_g) G_g, 4 noktalı Gauss kuralı.
Bileşen biçimi: Kg_e[3a+i, 3b+k] = δ_ik Σ_g w_g det J_g ∇N_aᵀ S_g ∇N_b.
`sigma0` (4, 6), Voigt [xx, yy, zz, xy, xz, yz]; kayma bileşenleri tensör bileşenidir. SPEC Gauss noktalarının
sırasını sabitlemez: satırların `tet10.stress_gauss` sırasında olduğu varsayılır ve o sıra testte ölçülür
(`gauss_sirasi`).
"""

from __future__ import annotations

import numpy as np
import pytest
import scipy.sparse as sp

from core.assembly import assemble_Kg
from core.elements import tet10
from core.model import Element, Material, Model, ModelError, Node
from tests.benchmarks.tet10_ag import (
    GAUSS_L,
    GAUSS_W,
    KENARLAR,
    B_matrisi,
    D_matrisi,
    dN_dx,
    koordinatlar,
    kutu_agi10,
)

E, NU = 210_000.0, 0.3

# Sağ el köşe sırası (det > 0)
KOSELER = np.array([[0.3, -0.2, 0.1], [2.1, 0.4, -0.3], [0.5, 1.7, 0.2], [0.2, 0.6, 1.9]])
# Gauss noktası başına farklı gerilme: nokta sırası ve toplama hatası görünür olur
SIGMA_A = np.array(
    [
        [120.0, -35.0, 60.0, 14.0, -22.0, 9.0],
        [-40.0, 80.0, 5.0, -30.0, 11.0, 47.0],
        [10.0, 25.0, -90.0, 6.0, 33.0, -18.0],
        [70.0, 0.0, 15.0, -12.0, 4.0, 28.0],
    ]
)
SIGMA_B = np.array(
    [
        [-15.0, 42.0, 8.0, 21.0, -7.0, 3.0],
        [55.0, -60.0, 31.0, 2.0, 19.0, -26.0],
        [0.0, 12.0, 77.0, -45.0, 5.0, 10.0],
        [-33.0, 9.0, -20.0, 16.0, -13.0, 38.0],
    ]
)


def _kg_gerekli() -> None:
    """Kod aşaması gelene kadar bu testler "uygulanmamış" sayılır (kök conftest.py kuralı)."""
    if not hasattr(tet10, "kg"):
        raise NotImplementedError("SPEC 68a aşama 2: tet10.kg henüz yok")


def tet(egri: bool = False) -> Model:
    """Tek tet10 eleman; egri=True ise kenar düğümleri orta noktadan kaydırılır (det J değişken)."""
    kenar = np.array([(KOSELER[i] + KOSELER[j]) / 2 for i, j in KENARLAR])
    if egri:
        kenar = kenar + np.random.default_rng(7).uniform(-0.08, 0.08, size=kenar.shape)
    X = np.vstack([KOSELER, kenar])
    return Model(
        dim=3,
        nodes=[Node(i + 1, *x) for i, x in enumerate(X)],
        elements=[Element(1, "tet10", list(range(1, 11)), "m")],
        materials=[Material("m", E, NU)],
    )


def tensor(s: np.ndarray) -> np.ndarray:
    """Voigt [xx, yy, zz, xy, xz, yz] → 3 × 3 (kayma bileşenleri tensör bileşenidir)."""
    return np.array([[s[0], s[3], s[4]], [s[3], s[1], s[5]], [s[4], s[5], s[2]]])


def G_matrisi(dN: np.ndarray) -> np.ndarray:
    """G (9 × 30): satır 3i + j = ∂u_i/∂x_j, sütun 3a + i."""
    G = np.zeros((9, 30))
    for a in range(10):
        for i in range(3):
            G[3 * i : 3 * i + 3, 3 * a + i] = dN[a]
    return G


def gauss_sirasi(m: Model, e: Element) -> list[int]:
    """
    `tet10.stress_gauss`'un g. satırı testin hangi GAUSS_L noktasıdır? İkinci dereceden bir alanın
    σ = D B d değerleri dört noktada farklıdır; satırlar değerle eşlenir.
    """
    X = koordinatlar(m, e)
    d = np.column_stack([X[:, 0] ** 2, X[:, 1] ** 2, X[:, 2] ** 2]).ravel() * 1e-3
    u = np.zeros(m.n_dof)
    u[[m.dof_index(n, a) for n in e.nodes for a in ("ux", "uy", "uz")]] = d
    D = D_matrisi(E, NU)
    ref = np.array([D @ B_matrisi(dN_dx(X, L)[0]) @ d for L in GAUSS_L])
    sira = []
    for satir in tet10.stress_gauss(e, m, u):
        fark = np.abs(ref - satir).max(axis=1)
        sira.append(int(fark.argmin()))
        assert fark.min() <= 1e-9 * np.abs(ref).max()
    assert sorted(sira) == [0, 1, 2, 3]
    return sira


def kg_beklenen(m: Model, e: Element, s: np.ndarray) -> np.ndarray:
    X = koordinatlar(m, e)
    K = np.zeros((30, 30))
    for g, s_g in zip(gauss_sirasi(m, e), s, strict=True):
        L = GAUSS_L[g]
        dN, detJ = dN_dx(X, L)
        G = G_matrisi(dN)
        K += GAUSS_W * detJ * G.T @ np.kron(np.eye(3), tensor(s_g)) @ G
    return K


def kg(model: Model, s: np.ndarray) -> np.ndarray:
    _kg_gerekli()
    return tet10.kg(model.elements[0], model, np.asarray(s, dtype=float))


def hacim(X: np.ndarray) -> float:
    return sum(GAUSS_W * dN_dx(X, L)[1] for L in GAUSS_L)


egri_mi = pytest.mark.parametrize("egri", [False, True], ids=["duz", "egri"])


# --- K1 ---------------------------------------------------------------------------------


@egri_mi
@pytest.mark.parametrize("s", [SIGMA_A, SIGMA_B], ids=["A", "B"])
def test_kg_boyut_ve_simetri(s, egri):
    K = kg(tet(egri), s)
    assert K.shape == (30, 30)
    np.testing.assert_allclose(K, K.T, rtol=0, atol=1e-13 * np.abs(K).max())


def test_kg_sigma_ile_dogrusal():
    m = tet(egri=True)
    a, b = 2.5, -0.7
    sol = kg(m, a * SIGMA_A + b * SIGMA_B)
    sag = a * kg(m, SIGMA_A) + b * kg(m, SIGMA_B)
    np.testing.assert_allclose(sol, sag, rtol=0, atol=1e-12 * np.abs(sag).max())
    np.testing.assert_array_equal(kg(m, np.zeros((4, 6))), np.zeros((30, 30)))


@egri_mi
@pytest.mark.parametrize("s", [SIGMA_A, SIGMA_B], ids=["A", "B"])
def test_kg_rijit_oteleme_cekirdekte(s, egri):
    """Kg · t = 0 (abs 1e-12·‖Kg‖)."""
    K = kg(tet(egri), s)
    for d in range(3):
        t = np.zeros(30)
        t[d::3] = 1.0
        np.testing.assert_allclose(K @ t, 0.0, atol=1e-12 * np.linalg.norm(K))


@egri_mi
@pytest.mark.parametrize("p", [75.0, -40.0])
def test_kg_hidrostatik(p, egri):
    """σ0 = p I → Kg_e = p Σ_g w_g det J_g G_gᵀ G_g (göreli 1e-12)."""
    m = tet(egri)
    X = koordinatlar(m, m.elements[0])
    beklenen = np.zeros((30, 30))
    for L in GAUSS_L:
        dN, detJ = dN_dx(X, L)
        G = G_matrisi(dN)
        beklenen += p * GAUSS_W * detJ * G.T @ G
    K = kg(m, np.tile([p, p, p, 0.0, 0.0, 0.0], (4, 1)))
    np.testing.assert_allclose(K, beklenen, rtol=0, atol=1e-12 * np.abs(beklenen).max())


@egri_mi
@pytest.mark.parametrize("s", [SIGMA_A, SIGMA_B], ids=["A", "B"])
def test_kg_genel_gerilme_formulu(s, egri):
    """Gauss noktası başına farklı σ0 ile 4 noktalı kural formülü."""
    m = tet(egri)
    beklenen = kg_beklenen(m, m.elements[0], s)
    np.testing.assert_allclose(kg(m, s), beklenen, rtol=0, atol=1e-12 * np.abs(beklenen).max())


def test_kg_dogrusal_alan_enerjisi():
    """
    Sabit σ0, u = H x (sabit gradyan): uᵀ Kg u = ∫ tr(H S Hᵀ) dV = V tr(H S Hᵀ).
    Şekil fonksiyonlarından bağımsız kapalı form.
    """
    m = tet()
    X = koordinatlar(m, m.elements[0])
    H = np.array([[0.2, -0.5, 0.3], [0.7, 0.1, -0.4], [-0.6, 0.9, 0.25]])
    u = (X @ H.T).ravel()
    s = SIGMA_A[0]
    V = np.linalg.det(KOSELER[1:] - KOSELER[0]) / 6.0
    assert hacim(X) == pytest.approx(V, rel=1e-12)
    beklenen = V * np.trace(H @ tensor(s) @ H.T)
    assert u @ kg(m, np.tile(s, (4, 1))) @ u == pytest.approx(beklenen, rel=1e-11)


def test_kg_yassi_eleman_hatasi():
    """Bütün düğümler z = 0 düzleminde: det J = 0 → ModelError."""
    m = tet()
    for n in m.nodes:
        n.z = 0.0
    with pytest.raises(ModelError):
        kg(m, SIGMA_A)


# --- assemble_Kg -------------------------------------------------------------------------------


def test_assemble_Kg_eleman_toplami():
    """Çarpık Kuhn kutusunda global Kg = eleman matrislerinin DOF'lara göre toplamı."""
    _kg_gerekli()
    m = kutu_agi10(4.0, 2.0, 3.0, 2, 1, 1, Material("celik", E, NU), kaydirma=0.15, tohum=5)
    rng = np.random.default_rng(0)
    s = {e.id: rng.normal(scale=50.0, size=(4, 6)) for e in m.elements}
    Kg = assemble_Kg(m, s)
    assert sp.issparse(Kg)
    assert Kg.shape == (m.n_dof, m.n_dof)
    beklenen = np.zeros((m.n_dof, m.n_dof))
    for e in m.elements:
        d = np.array([m.dof_index(n, a) for n in e.nodes for a in ("ux", "uy", "uz")])
        beklenen[np.ix_(d, d)] += kg_beklenen(m, e, s[e.id])
    np.testing.assert_allclose(Kg.toarray(), beklenen, rtol=0, atol=1e-11 * np.abs(beklenen).max())


def test_assemble_Kg_eksik_eleman_gerilmesi():
    _kg_gerekli()
    m = kutu_agi10(4.0, 2.0, 3.0, 1, 1, 1, Material("celik", E, NU))
    s = {e.id: np.zeros((4, 6)) for e in m.elements[1:]}
    with pytest.raises(ModelError):
        assemble_Kg(m, s)


# --- K2'nin tet10 karşılığı: çubuk (Rayleigh oranı) --------------------------------------------


def test_kg_cubuk_rayleigh_parabol_tam():
    """
    Düzgün σ_zz = P/A, enine alan u_x = (z/L)²: φᵀ Kg φ = P ∫ (w')² dz = 4P/(3L).
    tet10 bu alanı tam temsil eder, integrand 2. derecedir ve 4 noktalı kural tamdır (göreli 1e-10).
    """
    _kg_gerekli()
    b, L, P = 2.0, 40.0, 500.0
    m = kutu_agi10(b, b, L, 1, 1, 10, Material("celik", E, NU))
    s = np.tile([0.0, 0.0, P / b**2, 0.0, 0.0, 0.0], (4, 1))
    Kg = assemble_Kg(m, {e.id: s for e in m.elements})
    phi = np.zeros(m.n_dof)
    for n in m.nodes:
        phi[m.dof_index(n.id, "ux")] = (n.z / L) ** 2
    assert phi @ (Kg @ phi) == pytest.approx(4.0 * P / (3.0 * L), rel=1e-10)
