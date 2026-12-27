"""
SPEC 47c testlerinin ortak yardımcıları: beklenen değerleri köprüden bağımsız kurmak.

Ağ `mesh.tet_mesh` + `boundary_triangles` (SPEC 12), çözüm `core.solver.solve` + `nodal_stress_tensors` +
`von_mises` + `principal_stresses` (SPEC 11, 13), eleman hacmi ve barisentrik ara değer elle (numpy).
İki eleman derecesi de desteklenir: tet4 (order 1) ve tet10 (order 2, SPEC 67a; düğüm sırası C3D10, sınır
üçgeni 3 köşe + 1–2, 2–3, 3–1 kenar düğümü). tet10 şekil fonksiyonları `tests/benchmarks/tet10_ag.py`'den.
Örnek işler OCCT ve gmsh ister: bunları kullanan testler `@pytest.mark.occt` ile işaretlidir ve gmsh'i
`pytest.importorskip("gmsh")` ile ister (SPEC 47 kabul kriterleri).
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from tests.benchmarks.tet10_ag import GAUSS_L, GAUSS_W, N, dN_dxi

ANALIZ = "/api/ekran/analiz"
ORNEK_ADLARI = ("delikli_plaka", "konsol_kiris")
KONTROL_ALANLARI = {"kimlik", "baslik", "deger", "birim", "durum", "aciklama", "spec"}


def jt(x):
    """JSON gidiş-dönüşü (nan/inf yasak)."""
    return json.loads(json.dumps(x, allow_nan=False))


def ornek(ad: str):
    """Örnek tanımı (`_analiz_ornekler.ORNEKLER`); gmsh yoksa atlanır (OCCT işareti testte)."""
    pytest.importorskip("gmsh", reason="gmsh kurulu değil (pip install -e .[mesh])")
    from tezgah.ekranlar import _analiz_ornekler as ao

    return ao.ORNEKLER[ad]()


def ag_modeli(tanim, h: float | None = None):
    """Tanımın temiz ağı, doğrudan SPEC 12 / 67a ile: (model, düğüm kimlikleri, X, çizilen sınır üçgenleri).

    Üçgenler hep (m, 3): tet4'te `boundary_triangles`, tet10'da onun `duz_ucgenler` bölünmesi.
    """
    from mesh import boundary_triangles, tet_mesh

    m = tet_mesh(
        tanim.parca,
        tanim.h if h is None else h,
        tanim.malzeme,
        order=tanim.order,
        refine=tanim.refine,
        max_nodes=tanim.max_nodes,
    )
    ids = np.array([n.id for n in m.nodes], dtype=np.int64)
    X = np.array([[n.x, n.y, n.z] for n in m.nodes], dtype=float)
    return m, ids, X, duz_ucgenler(boundary_triangles(m))


def duz_ucgenler(tris) -> np.ndarray:
    """6 düğümlü üçgen (köşe a, b, c; kenar ab, bc, ca) → 4 düz üçgen, dönüş yönü korunur; (k, 3) aynen döner.

    Üç köşe üçgeni (köşe + ona komşu iki kenar düğümü) ve ortadaki (üç kenar düğümü).
    """
    T = np.asarray(tris, dtype=np.int64)
    if T.shape[1] == 3:
        return T
    a, b, c, ab, bc, ca = T.T
    return np.stack([a, ab, ca, ab, b, bc, ca, bc, c, ab, bc, ca], axis=1).reshape(-1, 3)


def ucgen_kumesi(tris) -> list[tuple[int, ...]]:
    """Yönlü üçgenlerin sıradan bağımsız karşılaştırması: en küçük düğüm başa döndürülür, satırlar sıralanır.

    Tekrarlar ve dönüş yönü (dış normal) korunur; yalnız satır sırası ve başlangıç köşesi önemsizdir.
    """
    satir = []
    for tr in np.asarray(tris).tolist():
        i = tr.index(min(tr))
        satir.append(tuple(tr[i:] + tr[:i]))
    return sorted(satir)


def L_kutu(parca) -> float:
    lo, hi = parca.bbox
    return float(np.linalg.norm(np.asarray(hi) - np.asarray(lo)))


def tet_dizileri(model) -> tuple[np.ndarray, np.ndarray]:
    """(X (nd, 3), tet düğüm indeksleri (ne, 4) ya da tet10'da (ne, 10)) model.nodes sırasıyla."""
    turler = {e.type for e in model.elements}
    assert turler in ({"tet4"}, {"tet10"}), turler
    idx = {n.id: i for i, n in enumerate(model.nodes)}
    X = np.array([[n.x, n.y, n.z] for n in model.nodes], dtype=float)
    E = np.array([[idx[k] for k in e.nodes] for e in model.elements], dtype=np.int64)
    assert E.shape[1] == (4 if turler == {"tet4"} else 10)
    return X, E


def eleman_hacmi(model) -> float:
    """tet4: Σ |det[x1 − x0, x2 − x0, x3 − x0]| / 6; tet10: Σ_e Σ_g w_g det J (SPEC 67a, 4 noktalı Gauss)."""
    X, E = tet_dizileri(model)
    P = X[E]
    if E.shape[1] == 10:
        detJ = [np.linalg.det(np.einsum("eai,ak->eik", P, dN_dxi(L))) for L in GAUSS_L]
        assert np.min(detJ) > 0
        return float(GAUSS_W * np.sum(detJ))
    D = np.linalg.det(np.stack([P[:, 1] - P[:, 0], P[:, 2] - P[:, 0], P[:, 3] - P[:, 0]], axis=-1))
    return float(np.abs(D).sum() / 6.0)


def _tet10_yerel(A: np.ndarray, p: np.ndarray, lam: np.ndarray) -> np.ndarray:
    """İzoparametrik eşlemenin tersi: x(λ) = Σ_a N_a(λ) x_a = p denkleminin Newton çözümü (4,), Σλ = 1."""
    xi = lam[1:].copy()  # ξ = (λ2, λ3, λ4), tet10_ag.dN_dxi ile aynı
    for _ in range(50):
        L = np.concatenate([[1.0 - xi.sum()], xi])
        d = np.linalg.solve(A.T @ dN_dxi(L), p - N(L) @ A)
        xi += d
        if np.abs(d).max() < 1e-14:
            break
    return np.concatenate([[1.0 - xi.sum()], xi])


def barisentrik_sonda(model, degerler, p0, p1, n: int, eps: float = 1e-9):
    """[p0, p1] üzerinde n eşit aralıklı noktada, içeren tetin (λ ≥ −eps) ara değeri (elle).

    tet4: Σ λ_a v_a. tet10: Σ N_a(λ) v_a, λ eğri kenarı da hesaba katan ters eşlemeden (`_tet10_yerel`).
    """
    X, E = tet_dizileri(model)
    v = np.asarray(degerler, dtype=float)
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    t = np.linspace(0.0, 1.0, n)
    P = p0 + t[:, None] * (p1 - p0)
    s = t * np.linalg.norm(p1 - p0)
    A = X[E]
    M = np.stack([A[:, 1] - A[:, 0], A[:, 2] - A[:, 0], A[:, 3] - A[:, 0]], axis=-1)  # (ne, 3, 3)
    Minv = np.linalg.inv(M)
    deger = np.zeros(n)
    iceride = np.zeros(n, dtype=np.uint8)
    for k, p in enumerate(P):
        l123 = np.einsum("eij,ej->ei", Minv, p - A[:, 0])
        lam = np.column_stack([1.0 - l123.sum(axis=1), l123])
        if E.shape[1] == 10:
            # Düz kenarlı λ yalnız aday seçer (kenar eğriliği payı 0.3); karar ters eşlemenin λ'sıyla verilir.
            for e in np.flatnonzero((lam >= -0.3).all(axis=1)):
                L = _tet10_yerel(A[e], p, lam[e])
                if (L >= -eps).all():
                    deger[k] = float(N(L) @ v[E[e]])
                    iceride[k] = 1
                    break
            continue
        ok = np.flatnonzero((lam >= -eps).all(axis=1))
        if len(ok):
            e = ok[0]
            deger[k] = float(lam[e] @ v[E[e]])
            iceride[k] = 1
    return s, deger, iceride


def cozum(model):
    """Doğrudan SPEC 11 / 13: (u (nd, 3), σ (nd, 6) core sırası, vm (nd,), asal (nd, 3), Result)."""
    from core.post import nodal_stress_tensors, principal_stresses, von_mises
    from core.solver import solve

    r = solve(model)
    u = np.asarray(r.u, dtype=float).reshape(-1, 3)
    S = nodal_stress_tensors(model, r.u)
    sigma = np.array([S[n.id] for n in model.nodes], dtype=float)
    return u, sigma, von_mises(sigma), principal_stresses(sigma), r


def toplamlar(model, r) -> tuple[np.ndarray, np.ndarray]:
    """(tepki toplamı (3,), Load toplamı (3,)) eksen başına."""
    R = np.asarray(r.reactions, dtype=float).reshape(-1, 3).sum(axis=0)
    F = np.zeros(3)
    for ld in model.loads:
        F[("ux", "uy", "uz").index(ld.dof)] += ld.value
    return R, F


def kontrol(kontroller: list[dict], kimlik: str) -> dict:
    k = [x for x in kontroller if x["kimlik"] == kimlik]
    assert len(k) == 1, (kimlik, [x["kimlik"] for x in kontroller])
    assert set(k[0]) == KONTROL_ALANLARI, k[0]
    assert k[0]["durum"] in ("tamam", "uyari", "hata")
    return k[0]


def kimlikler(kontroller: list[dict]) -> set[str]:
    return {k["kimlik"] for k in kontroller}
