"""SPEC AT9 K1–K4 — mesafeli kesim (`extrude_cut`, `depth` verildi) gövde içindeki eskizde fazla kaldırmamalı.

Beklenen değerler kapalı formdur: kesilen hacim ΔV = A_bölge · depth (kesici tam olarak
[düzlem, düzlem − depth·normal] arası). Uydurma geometri: blok 40×40×20 (min köşe orijinde, üst yüz z = 20).
Bugünkü kodda kesici düzlemin PAY kadar üstünden başladığı için gövde içi düzlemde ΔV = A·(depth + PAY);
o testler `xfail(strict=True)` ile işaretlidir, kod düzelince işaret kaldırılır.
"""

from __future__ import annotations

import pytest

pytest.importorskip("build123d", reason='build123d kurulu değil (pip install -e ".[cad]")')

from geometry.extrude import extrude, extrude_cut  # noqa: E402
from geometry.features import block  # noqa: E402
from geometry.part import GeometryError  # noqa: E402
from sketch.model import Plane, SegLine, SketchRegion  # noqa: E402

pytestmark = pytest.mark.occt

A, B, C = 40.0, 40.0, 20.0
V0 = A * B * C  # 32 000 mm³
KENAR = 10.0  # kare bölge kenarı
ALAN = KENAR * KENAR  # 100 mm²
DEPTH = 5.0
DV = ALAN * DEPTH  # 500 mm³ (K1, K2)
TOL_V = 1e-6  # mm³ (SPEC: ±1e-6)

AT9_HATA = pytest.mark.xfail(
    strict=True,
    reason="AT9: kesici düzlemin PAY kadar üstünden başlıyor (bugün ΔV = A·(depth + PAY))",
)


def kare(u0: float = 15.0, v0: float = 15.0, w: float = KENAR) -> SketchRegion:
    """CCW kare bölge (uv)."""
    k = [(u0, v0), (u0 + w, v0), (u0 + w, v0 + w), (u0, v0 + w)]
    return SketchRegion(tuple(SegLine(k[i], k[(i + 1) % 4]) for i in range(4)))


def yatay(z: float, nz: float = 1.0) -> Plane:
    """z yüksekliğinde yatay düzlem; normal ±Z, xdir dünya X."""
    return Plane((0.0, 0.0, z), (0.0, 0.0, nz), (1.0, 0.0, 0.0))


def katman(z0: float, z1: float, u0: float = 15.0, v0: float = 15.0):
    """Karenin altındaki [z0, z1] dilimini dolduran kutu (kalan malzemeyi ölçmek için)."""
    return extrude([kare(u0, v0)], yatay(z0), z1 - z0, name="olcu")


def kalan(part, z0: float, z1: float) -> float:
    """Parçanın kare izdüşümü içindeki [z0, z1] dilimindeki malzeme hacmi."""
    ortak = part.common(katman(z0, z1))
    return 0.0 if ortak is None else ortak.volume


# --- K1: düzlem gövdenin içinde ----------------------------------------------------------------------


@AT9_HATA
def test_k1_govde_ici_duzlem_tam_depth_kadar_keser():
    """Düzlem z = 10, depth = 5 → kesici z ∈ [5, 10]; ΔV = 10·10·5 = 500 (bugün 600)."""
    p = block(A, B, C)
    q = extrude_cut(p, [kare()], yatay(10.0), DEPTH)
    assert p.volume - q.volume == pytest.approx(DV, abs=TOL_V)


@AT9_HATA
def test_k1_duzlemin_ustundeki_malzeme_kalir():
    """Düzlemin üstü (z ∈ [10, 20]) hiç kesilmez: kare altındaki dilim tam dolu kalır (10·10·10 = 1000)."""
    q = extrude_cut(block(A, B, C), [kare()], yatay(10.0), DEPTH)
    assert kalan(q, 10.0, C) == pytest.approx(ALAN * 10.0, abs=TOL_V)


def test_k1_kesilen_dilim_bos_alt_dilim_dolu():
    """z ∈ [5, 10] boşalır (0), z ∈ [0, 5] dolu kalır (500); depth aşılmaz."""
    q = extrude_cut(block(A, B, C), [kare()], yatay(10.0), DEPTH)
    assert kalan(q, 5.0, 10.0) == pytest.approx(0.0, abs=TOL_V)
    assert kalan(q, 0.0, 5.0) == pytest.approx(ALAN * 5.0, abs=TOL_V)


@AT9_HATA
def test_k1_ters_normal_govde_ici():
    """Normal −Z, düzlem z = 10 → kesim +Z yönünde z ∈ [10, 15]; ΔV = 500, z ∈ [5, 10] dolu kalır."""
    p = block(A, B, C)
    q = extrude_cut(p, [kare()], yatay(10.0, nz=-1.0), DEPTH)
    assert p.volume - q.volume == pytest.approx(DV, abs=TOL_V)
    assert kalan(q, 15.0, C) == pytest.approx(ALAN * 5.0, abs=TOL_V)


@AT9_HATA
def test_k1_yan_duzlem_govde_ici():
    """Düzlem x = 20 (normal +X, gövdenin ortası), depth = 5 → ΔV = 500 (eksene bağlı olmamalı)."""
    p = block(A, B, C)
    pl = Plane((20.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    q = extrude_cut(p, [kare(15.0, 5.0)], pl, DEPTH)
    assert p.volume - q.volume == pytest.approx(DV, abs=TOL_V)


# --- K2: düzlem üst yüzde -----------------------------------------------------------------------------


def test_k2_ust_yuz_hacim():
    """Düzlem z = 20 (üst yüz), depth = 5 → ΔV = 500."""
    p = block(A, B, C)
    q = extrude_cut(p, [kare()], yatay(C), DEPTH)
    assert p.volume - q.volume == pytest.approx(DV, abs=TOL_V)


def test_k2_ust_yuz_es_duzlem_artigi_yok():
    """Kör cep: blok 6 yüz + cep 4 yan + 1 taban = 11 yüz; üst yüzde teğet artık yüz kalmaz."""
    q = extrude_cut(block(A, B, C), [kare()], yatay(C), DEPTH)
    assert len(q.shape.faces()) == 11
    assert len(q.shape.solids()) == 1


# --- K3: boydan boya kesim değişmez -------------------------------------------------------------------


def test_k3_boydan_boya_ust_yuzden():
    """depth = None, düzlem üst yüzde → ΔV = 10·10·20 = 2000 (bugünkü davranış)."""
    p = block(A, B, C)
    q = extrude_cut(p, [kare()], yatay(C), None)
    assert p.volume - q.volume == pytest.approx(ALAN * C, abs=TOL_V)


# --- K4: düzlem gövdenin tamamen dışında --------------------------------------------------------------


def test_k4_govde_ustunde_duzlem_hata():
    """Düzlem z = 30, depth = 5 → kesici z ∈ [25, 30], gövdeye değmez → GeometryError."""
    p = block(A, B, C)
    with pytest.raises(GeometryError):
        extrude_cut(p, [kare()], yatay(30.0), DEPTH)


def test_k4_ust_yuze_tam_degen_kesici_hata():
    """Düzlem z = 25, depth = 5 → kesici z ∈ [20, 25], gövdeye yalnız yüzden değer, hacim kaldırmaz."""
    p = block(A, B, C)
    with pytest.raises(GeometryError):
        extrude_cut(p, [kare()], yatay(25.0), DEPTH)
