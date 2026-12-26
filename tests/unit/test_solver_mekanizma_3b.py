"""
Çözücünün 3B mekanizma kararı: mesnedi eksik katı model → ModelError, yeterli mesnetli → çözüm.

Beklentiler katı cisim mekaniğinden gelir, core/solver.py okunmadan yazıldı. Bağlı bir katının
6 rijit hareketi vardır (3 öteleme + 3 dönme); mesnetler hepsini engellemelidir:
    mesnet yok              → 6 serbest hareket
    tek düğüm tam tutulu    → 3 (düğüm etrafında dönmeler)
    tek kenar tam tutulu    → 1 (kenar etrafında dönme)
    3-2-1 mesnet            → 0 (statikçe belirli: tepkiler rijitlikten bağımsız)
    alt yüz tam tutulu      → 0
Kenardan mafsallı iki kutuda toplam rijit hareket sayısı 6 değil 7'dir (ortak kenar etrafında
birbirine göre dönme): birini tutmak ötekini tutmaz.

Karar ağ boyundan, eleman tipinden, modelin konum ve yönünden ve yükten bağımsız olmalıdır.
"""

from __future__ import annotations

import itertools

import numpy as np
import pytest

from core.assembly import assemble_F, assemble_K
from core.model import BC, DOF_NAMES, Element, Load, Material, Model, ModelError, Node
from core.solver import solve
from tests.benchmarks.tet10_ag import ikinci_derece, kutu_agi10
from tests.benchmarks.tet_ag import kutu_agi

CELIK = Material("celik", 210000.0, 0.3)
AG = {"tet4": kutu_agi, "tet10": kutu_agi10}
EKSENLER = tuple(DOF_NAMES)  # ("ux", "uy", "uz")

# (nx, ny, nz) -> kutu boyutları [mm]
KUTULAR = {
    (1, 1, 1): (10.0, 10.0, 10.0),
    (3, 3, 3): (30.0, 20.0, 25.0),
    (6, 6, 6): (30.0, 20.0, 25.0),
    (2, 2, 20): (10.0, 10.0, 100.0),
}
bolmeler = pytest.mark.parametrize("bolme", list(KUTULAR), ids=lambda b: "x".join(map(str, b)))
tipler = pytest.mark.parametrize("tip", ["tet4", "tet10"])
konumlar = pytest.mark.parametrize("dondur", [False, True], ids=["eksende", "dondurulmus"])


# --- yardımcılar ------------------------------------------------------------------------------


def _donme() -> np.ndarray:
    """Hiçbir ekseni koordinat eksenine paralel bırakmayan dönme: Rz(0.7) Ry(-0.4) Rx(1.1)."""
    (cx, sx), (cy, sy), (cz, sz) = ((np.cos(a), np.sin(a)) for a in (1.1, -0.4, 0.7))
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def _yerlestir(m: Model, dondur: bool) -> None:
    """Ağı yerinde döndürür ve öteler: x -> R x + t. Düğümler önceden (yerel eksende) seçilmelidir."""
    if dondur:
        R, t = _donme(), np.array([137.0, -58.0, 211.0])
        m.nodes = [Node(n.id, *(R @ n.xyz + t)) for n in m.nodes]


def _sec(m: Model, **sabit: float) -> list[int]:
    """Yerel koordinatı verilen değerlerde olan düğümler, ör. _sec(m, x=0, z=0) bir kenardır."""
    return [n.id for n in m.nodes if all(abs(getattr(n, k) - v) < 1e-9 for k, v in sabit.items())]


def _tut(m: Model, dugumler: list[int]) -> None:
    m.bcs += [BC(n, d) for n in dugumler for d in EKSENLER]


def _yukle(m: Model, dugumler: list[int]) -> None:
    """Eksenlere eğik toplam 100, -70, 40 N, düğümlere eşit bölünmüş."""
    m.loads += [
        Load(n, d, P / len(dugumler))
        for n in dugumler
        for d, P in zip(EKSENLER, (100.0, -70.0, 40.0), strict=True)
    ]


def _kutu(tip: str, bolme: tuple[int, int, int]) -> tuple[Model, tuple[float, float, float]]:
    boyut = KUTULAR[bolme]
    return AG[tip](*boyut, *bolme, CELIK), boyut


def _rijit_satir(x: np.ndarray, d: str) -> np.ndarray:
    """x noktasının d yönündeki yer değiştirmesi, rijit hareket (a, w) cinsinden: e_d · (a + w × x)."""
    e = np.eye(3)[DOF_NAMES[d]]
    return np.concatenate([e, np.cross(x, e)])


def _boyutsuz(m: Model) -> dict[int, np.ndarray]:
    """Merkezlenmiş ve model boyuna bölünmüş koordinatlar (rank ve moment hesabı için)."""
    X = np.array([n.xyz for n in m.nodes])
    X = (X - X.mean(axis=0)) / np.ptp(X, axis=0).max()
    return {n.id: x for n, x in zip(m.nodes, X, strict=True)}


def _serbest_rijit_hareket(m: Model) -> int:
    """Mesnetlerin engellemediği rijit hareket sayısı (yalnız geometri; K kullanılmaz)."""
    if not m.bcs:
        return 6
    X = _boyutsuz(m)
    J = np.array([_rijit_satir(X[bc.node], bc.dof) for bc in m.bcs])
    return 6 - int(np.linalg.matrix_rank(J, tol=1e-9))


def _mesnet_321(m: Model, A: int, B: int, C: int) -> None:
    """
    3-2-1 mesnet: A'da 3, B'de 2, C'de 1 DOF. Döndürülmüş ağda da en iyi koşullu olsun diye B ve C
    yönleri, 6x6 mesnet matrisinin en küçük tekil değerini en büyük yapan seçimdir.
    """
    X = _boyutsuz(m)

    def matris(yonler: tuple[tuple[str, str], str]) -> np.ndarray:
        ikili, tek = yonler
        cift = [(A, d) for d in EKSENLER] + [(B, d) for d in ikili] + [(C, tek)]
        return np.array([_rijit_satir(X[n], d) for n, d in cift])

    adaylar = itertools.product(itertools.combinations(EKSENLER, 2), EKSENLER)
    ikili, tek = max(adaylar, key=lambda y: np.linalg.svd(matris(y), compute_uv=False)[-1])
    m.bcs += [BC(A, d) for d in EKSENLER] + [BC(B, d) for d in ikili] + [BC(C, tek)]


def _cozum_dogru(m: Model) -> np.ndarray:
    """Çözer; sonluluk, mesnet değerleri, K u = F + R ve cismin kuvvet / moment dengesini denetler."""
    r = solve(m)
    u, R = np.asarray(r.u), np.asarray(r.reactions)
    assert u.shape == R.shape == (m.n_dof,)
    assert np.isfinite(u).all() and np.isfinite(R).all()
    assert np.abs(u).max() > 0.0

    tutulu = np.array([m.dof_index(bc.node, bc.dof) for bc in m.bcs])
    serbest = np.setdiff1d(np.arange(m.n_dof), tutulu)
    F = assemble_F(m)
    F_olcek = np.abs(F).sum()
    np.testing.assert_allclose(u[tutulu], 0.0, atol=1e-12 * np.abs(u).max())
    np.testing.assert_allclose(R[serbest], 0.0, atol=1e-6 * F_olcek)
    np.testing.assert_allclose(assemble_K(m) @ u, F + R, rtol=0, atol=1e-6 * F_olcek)

    # K'dan bağımsız denge: dış kuvvet + tepki toplamı ve momenti (model boyuna bölünmüş) sıfır
    X = np.array(list(_boyutsuz(m).values()))
    P = (F + R).reshape(-1, 3)
    np.testing.assert_allclose(P.sum(axis=0), 0.0, atol=1e-6 * F_olcek)
    np.testing.assert_allclose(np.cross(X, P).sum(axis=0), 0.0, atol=1e-6 * F_olcek)
    return u


# --- eksik mesnet: ModelError -----------------------------------------------------------------


@tipler
@bolmeler
@konumlar
@pytest.mark.parametrize("mesnet, serbest", [("yok", 6), ("tek_dugum", 3), ("tek_kenar", 1)])
def test_under_supported_box_raises(tip, bolme, dondur, mesnet, serbest):
    m, (L, _, h) = _kutu(tip, bolme)
    if mesnet == "tek_dugum":
        _tut(m, _sec(m, x=0, y=0, z=0))
    elif mesnet == "tek_kenar":
        _tut(m, _sec(m, x=0, z=0))
    _yukle(m, _sec(m, x=L, z=h))
    _yerlestir(m, dondur)
    assert _serbest_rijit_hareket(m) == serbest  # testin kendi güvencesi
    with pytest.raises(ModelError):
        solve(m)


@tipler
@konumlar
@pytest.mark.parametrize("yuk", ["yuksuz", "kenardan_gecen"])
def test_edge_hinge_raises_even_if_load_does_not_drive_it(tip, dondur, yuk):
    """Yük mekanizmayı çalıştırmasa da (yük yok, ya da dönme eksenine moment yok) çözüm tek değildir."""
    m, (_, b, _) = _kutu(tip, (3, 3, 3))
    kenar = _sec(m, x=0, z=0)
    _tut(m, kenar)
    if yuk == "kenardan_gecen":
        # y yönünde, kenara (y eksenine) paralel kuvvet: eksene göre momenti sıfır
        m.loads = [Load(n, "uy", 10.0) for n in _sec(m, y=b)]
    if dondur:
        F = {ld.node: ld.value * _donme()[:, 1] for ld in m.loads}
        m.loads = [Load(n, d, float(f[i])) for n, f in F.items() for i, d in enumerate(EKSENLER)]
    _yerlestir(m, dondur)
    assert _serbest_rijit_hareket(m) == 1
    with pytest.raises(ModelError):
        solve(m)


# --- mafsal: ortak kenarda birleşen iki kutu ----------------------------------------------------


def _mafsalli_kutular(tip: str, n: int) -> Model:
    """
    A = [0, 10]³ ve B = A + (10, 10, 0): yalnız x = y = 10 kenarı (z boyunca) ortak. Ortak kenarın
    düğümleri tektir; tet10'da kenar orta düğümleri de ortaktır (ikinci derece ağ birleşimden türetilir).
    """
    a = 10.0
    A, B = kutu_agi(a, a, a, n, n, n, CELIK), kutu_agi(a, a, a, n, n, n, CELIK)
    yeni_id = {}
    ortak_A, ortak_B = _sec(A, x=a, y=a), _sec(B, x=0, y=0)
    assert len(ortak_A) == len(ortak_B) == n + 1
    z_A = {round(A.node(i).z, 9): i for i in ortak_A}
    for i in ortak_B:
        yeni_id[i] = z_A[round(B.node(i).z, 9)]
    for d in B.nodes:
        if d.id not in yeni_id:
            yeni_id[d.id] = len(A.nodes) + 1
            A.nodes.append(Node(yeni_id[d.id], d.x + a, d.y + a, d.z))
    n_e = len(A.elements)
    A.elements += [Element(n_e + e.id, "tet4", [yeni_id[i] for i in e.nodes], e.material) for e in B.elements]
    return A if tip == "tet4" else ikinci_derece(A)


def _mafsal_enerjisiz(m: Model, B_ic: list[int], kenar: list[int]) -> bool:
    """
    Testin kendi güvencesi: B'nin ortak kenar etrafındaki dönmesi mesnetlere uyar ve hiçbir
    kuvvet doğurmaz (K v = 0), yani model gerçekten mekanizmadır.
    """
    p, q = m.node(kenar[0]).xyz, m.node(kenar[-1]).xyz
    v = np.zeros((len(m.nodes), 3))
    for i in B_ic:
        v[m.node_index(i)] = np.cross((q - p) / np.linalg.norm(q - p), m.node(i).xyz - p)
    v = v.ravel()
    K = assemble_K(m)
    tutulu = [m.dof_index(bc.node, bc.dof) for bc in m.bcs]
    return not v[tutulu].any() and np.abs(K @ v).max() < 1e-9 * abs(K).max() * np.abs(v).max()


mafsal_bolmeleri = pytest.mark.parametrize("n", [1, 3, 5])


@tipler
@mafsal_bolmeleri
@konumlar
def test_boxes_hinged_on_common_edge_raise_when_one_is_held(tip, n, dondur):
    m = _mafsalli_kutular(tip, n)
    _tut(m, _sec(m, x=0))  # A'nın dış yüzü; B ortak kenar etrafında döner
    _yukle(m, _sec(m, x=20))
    B_ic = [d.id for d in m.nodes if d.x > 10 + 1e-9 or d.y > 10 + 1e-9]
    kenar = _sec(m, x=10, y=10)
    _yerlestir(m, dondur)
    assert _mafsal_enerjisiz(m, B_ic, kenar)
    with pytest.raises(ModelError):
        solve(m)


@tipler
@mafsal_bolmeleri
@konumlar
def test_boxes_hinged_on_common_edge_solve_when_both_are_held(tip, n, dondur):
    """Aynı ağ, B'nin karşı kenarı da tutulu: mafsal kilitlenir, model çözülür."""
    m = _mafsalli_kutular(tip, n)
    _tut(m, _sec(m, x=0) + _sec(m, x=20, y=20))
    _yukle(m, _sec(m, x=20, y=10))
    _yerlestir(m, dondur)
    _cozum_dogru(m)


# --- yeterli mesnet: çözülmeli ------------------------------------------------------------------


@tipler
@bolmeler
@konumlar
def test_box_held_on_bottom_face_solves(tip, bolme, dondur):
    m, (_, _, h) = _kutu(tip, bolme)
    _tut(m, _sec(m, z=0))
    _yukle(m, _sec(m, z=h))
    _yerlestir(m, dondur)
    assert _serbest_rijit_hareket(m) == 0
    _cozum_dogru(m)


@tipler
@bolmeler
@konumlar
def test_box_on_321_supports_solves(tip, bolme, dondur):
    m, (L, b, h) = _kutu(tip, bolme)
    (A,), (B,), (C,) = _sec(m, x=0, y=0, z=0), _sec(m, x=0, y=0, z=h), _sec(m, x=L, y=0, z=0)
    _yukle(m, _sec(m, x=L, y=b))
    _yerlestir(m, dondur)
    _mesnet_321(m, A, B, C)
    assert len(m.bcs) == 6 and _serbest_rijit_hareket(m) == 0
    _cozum_dogru(m)


@konumlar
def test_slender_tet10_bar_on_321_supports_solves(dondur):
    """1000 x 30 x 7 mm çubuk: çok esnek ama mekanizma değil; narinlik ModelError'a yol açmamalı."""
    L, b, h = 1000.0, 30.0, 7.0
    m = kutu_agi10(L, b, h, 50, 2, 1, CELIK)
    (A,), (B,), (C,) = _sec(m, x=0, y=0, z=0), _sec(m, x=L, y=0, z=0), _sec(m, x=0, y=b, z=0)
    _yukle(m, _sec(m, x=L / 2, z=h))
    _yerlestir(m, dondur)
    _mesnet_321(m, A, B, C)
    assert len(m.bcs) == 6 and _serbest_rijit_hareket(m) == 0
    _cozum_dogru(m)
