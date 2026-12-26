"""
G-code → kesilen parça: planlayıcının programı bağımsız simülatörde kesilir, sonuç parçayla karşılaştırılır.

`gcode_sim` hareketleri LinuxCNC `rs274`'ten (kuruluysa) ve `gcode_ref.RefMachine`'den alır; matkap ucu
gerçekteki gibi konidir (φ = 118°). Beklenen yükseklik parçanın ölçülerinden kapalı formla kurulur;
`cam.sim` ve OCCT ağı kullanılmaz.

Parça A: 80×60×20 blok, 40×25×8 cep (r = 6), köşelerde 4 × Ø6.6 boydan.
Parça B: 100×70×25 blok, x > 70'te 10 mm kademe, 50×40×12 adalı cep (r = 5, ada Ø16), ada ortasında
M6 lamba (Ø11×6.4, Ø6.6 boydan), kademede Ø8 boydan ve Ø6.8 kör; stokun yanlarında 1.5 mm pay, iki çene.
Parça C: 60×40×20 blok, en küçük frezenin (Ø10) sığmadığı 8×8×6 cep, tabanından Ø6.6 boydan delik.
Ölçüler ve kesme verileri uydurmadır.
"""

from __future__ import annotations

import math
import shutil
from functools import lru_cache

import numpy as np
import pytest

pytest.importorskip("build123d", reason='build123d kurulu değil (pip install -e ".[cad]")')

import build123d as bd  # noqa: E402

from cam.gcode import FANUC, GRBL  # noqa: E402
from cam.gcode.dialect import HAAS  # noqa: E402
from cam.model import CuttingData, Stock, Tool, ToolHolder, ToolKind, ToolLibrary  # noqa: E402
from cam.offset import offset  # noqa: E402
from cam.plan import plan_mill  # noqa: E402
from cam.profile import Arc, Profile, Region  # noqa: E402
from geometry.features import block, hole, pocket  # noqa: E402
from geometry.holes import counterbore_hole  # noqa: E402
from geometry.part import Part  # noqa: E402
from tests.reference.gcode_check import safety  # noqa: E402
from tests.reference.gcode_ref import RefMachine  # noqa: E402
from tests.reference.gcode_sim import SimTool, karsilastir, kes, rs274_run  # noqa: E402

pytestmark = pytest.mark.occt

PHI = 118.0
GOVDE, L_TUTUCU = 20.0, 60.0  # tutucu yarıçapı ve ölçü boyu
PAY = 0.05  # mm, duvar konumu denetimi
TOL = 2e-3  # mm: 3 ondalık yuvarlama + yay kirişi
LEHCELER = [pytest.param(d, id=d.name) for d in (FANUC, HAAS, GRBL)]
YORUMCULAR = [
    "ref",
    pytest.param(
        "rs274", marks=pytest.mark.skipif(shutil.which("rs274") is None, reason="LinuxCNC rs274 kurulu değil")
    ),
]


def takim(id, kind, D, kesici, **cd) -> Tool:
    return Tool(
        id,
        f"{kind.value}{D:g}",
        kind,
        D=D,
        flute_length=kesici,
        flutes=3 if kind is ToolKind.FLAT else 2,
        stickout=kesici + 10.0,
        holder=ToolHolder("tutucu", gauge_length=L_TUTUCU, profile=((0.0, GOVDE), (40.0, GOVDE))),
        cutting={"al": CuttingData(**cd)},
        tip_angle=PHI if kind is ToolKind.DRILL else None,
    )


F, M = ToolKind.FLAT, ToolKind.DRILL
T16 = takim(1, F, 16.0, 30.0, Vc=300, fz=0.08, ap=4, ae=6)
T10 = takim(2, F, 10.0, 25.0, Vc=250, fz=0.05, ap=3, ae=4)
T6 = takim(3, F, 6.0, 18.0, Vc=180, fz=0.04, ap=2, ae=2.5)
MATKAP = [takim(10 + i, M, D, 45.0, Vc=80, fz=0.08) for i, D in enumerate((8.0, 6.6, 6.8))]
KUTUPHANE = ToolLibrary([T16, T10, T6, *MATKAP])


def sim_takimlari() -> dict[int, SimTool]:
    return {
        t.id: SimTool(t.D, t.flute_length, t.tip_angle, L_TUTUCU + t.stickout, ((t.stickout, GOVDE),))
        for t in KUTUPHANE.tools
    }


def kutu(s: Stock) -> tuple[float, ...]:
    return (s.xmin, s.ymin, s.zmin, s.xmax, s.ymax, s.zmax)


def yurut(program: str, d, yorumcu: str, tmp_path, ref: int):
    if yorumcu == "rs274":
        return rs274_run(program, sim_takimlari(), tmp_path, grbl_ref=ref if d is GRBL else None)
    # RefMachine G43.1'i (GRBL takım boyu ofseti) modellemez; ofseti rs274 yorumcusu sınar
    program = "".join(ln for ln in program.splitlines(True) if not ln.startswith("G43.1"))
    return RefMachine(tool_change=d.tool_change, peck_clearance=d.peck_clearance).run(program)


def ustten_kes(plan, d, yorumcu, tmp_path, degistir=lambda s: s):
    """Bağlama 1'in programı → (Kesim, güvenlik ihlalleri)."""
    s = plan.setups[0]
    ref = plan.ops[0].tool_id
    tr = yurut(degistir(plan.gcode(KUTUPHANE, d)[0]), d, yorumcu, tmp_path, ref)
    guv = safety(tr, s.stock.zmax, require_tlo=d is not GRBL, require_wcs=d is not GRBL)
    return kes(tr, kutu(s.stock), sim_takimlari(), [kutu(f) for f in s.fixtures], cell=0.25), guv


def parcaya_uyar(k, hedef, z_alt: float = 0.0) -> None:
    k.z = np.maximum(k.z, z_alt)  # parçanın altına taşan delik parçada fazla kesim değildir
    f = karsilastir(k, hedef, PAY)
    assert f.dalma <= TOL, f"parçaya {f.dalma:.3f} mm dalma, yer {f.yer_dalma}"
    assert f.kalan <= TOL, f"{f.kalan:.3f} mm kesilmemiş malzeme ({f.kalan_hacim:.0f} mm³), yer {f.yer_kalan}"


def yuvarlak(X, Y, cx, cy, w, l, r):  # noqa: E741
    """Köşe yarıçaplı dikdörtgene işaretli uzaklık (içeride negatif)."""
    qx, qy = np.abs(X - cx) - (w / 2 - r), np.abs(Y - cy) - (l / 2 - r)
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r


# ------------------------------------------------------------------ parça A

DELIK_A = ((10, 10), (70, 10), (10, 50), (70, 50))


def hedef_A(X, Y):
    Z = np.where((X > 0) & (X < 80) & (Y > 0) & (Y < 60), 20.0, np.nan)
    Z = np.where(yuvarlak(X, Y, 40, 30, 40, 25, 6) < 0, 12.0, Z)
    for x, y in DELIK_A:
        Z = np.where(np.hypot(X - x, Y - y) < 3.3, 0.0, Z)
    return Z


@lru_cache
def plan_A(zmin: float):
    p = pocket(block(80, 60, 20), 40, 30, 40, 25, 8, r=6)
    for x, y in DELIK_A:
        p = hole(p, x, y, 6.6)
    return plan_mill(p, Stock(0, 0, zmin, 80, 60, 22), KUTUPHANE, "al")


@pytest.mark.parametrize("yorumcu", YORUMCULAR)
@pytest.mark.parametrize("d", LEHCELER)
def test_basit_parca(d, yorumcu, tmp_path):
    """Yüz alma + cep + 4 boydan delik: kesilen şekil parçanın kendisi, delikler altta tam çapta."""
    p = plan_A(-4.0)
    assert p.unplanned == ()
    k, guv = ustten_kes(p, d, yorumcu, tmp_path)
    assert guv == [] and k.ihlal == []
    parcaya_uyar(k, hedef_A)
    assert k.a_p[1] <= 4 + TOL and k.a_p[2] <= 3 + TOL  # kütüphanedeki ap aşılmıyor


def test_boydan_delik_stok_altina_sigmiyorsa_not(tmp_path):
    """Stok altı = parça altı: uç konisi (Ø6.6, 118° → 1.98 mm) parçada kalır; plan bunu söyler."""
    p = plan_A(0.0)
    notlar = [n for n in p.notes if n.code == "delik_tasma_kisildi"]
    assert len(notlar) == 4 and all("tam çapa açılmaz" in n.detail for n in notlar)
    k, _ = ustten_kes(p, FANUC, "ref", tmp_path)
    assert karsilastir(k, hedef_A, PAY).kalan == pytest.approx(3.3 / math.tan(math.radians(59)), abs=0.15)


# ------------------------------------------------------------------ parça B


def hedef_B(X, Y):
    Z = np.where((X > 0) & (X < 100) & (Y > 0) & (Y < 70), 25.0, np.nan)
    Z = np.where((X > 70) & np.isfinite(Z), 15.0, Z)
    r = np.hypot(X - 35, Y - 35)
    Z = np.where((yuvarlak(X, Y, 35, 35, 50, 40, 5) < 0) & (r > 8), 13.0, Z)
    Z = np.where(r < 5.5, 25 - 6.4, Z)
    Z = np.where(r < 3.3, 0.0, Z)
    Z = np.where(np.hypot(X - 85, Y - 15) < 4, 0.0, Z)
    r = np.hypot(X - 85, Y - 55)
    return np.where(r < 3.4, 3 + r / math.tan(math.radians(PHI / 2)), Z)  # kör delik: konik dip


@lru_cache
def plan_B():
    A = bd.Align
    sh = bd.Box(100, 70, 25, align=(A.MIN, A.MIN, A.MIN)) - bd.Pos(85, 35, 20) * bd.Box(30, 80, 10)
    sh -= bd.Pos(35, 35, 13) * bd.extrude(bd.RectangleRounded(50, 40, 5), 20)
    sh += bd.Pos(35, 35, 13) * bd.Cylinder(8, 12, align=(A.CENTER, A.CENTER, A.MIN))
    p = counterbore_hole(Part(sh.solids()[0]), 35, 35, "M6")
    p = hole(hole(p, 85, 15, 8), 85, 55, 6.8, depth=22)
    ceneler = (Stock(-10, -25, -20, 110, -1.5, 8), Stock(-10, 71.5, -20, 110, 95, 8))
    return plan_mill(p, Stock(-1.5, -1.5, -4, 101.5, 71.5, 27), KUTUPHANE, "al", fixtures=ceneler)


@pytest.mark.parametrize("yorumcu", YORUMCULAR)
@pytest.mark.parametrize("d", LEHCELER)
def test_kademeli_parca(d, yorumcu, tmp_path):
    """Yan paylı stok + mengene: hiçbir hızlı hareket malzemeye girmiyor, parça ölçüsünde.

    Düzeltmeden önce kenar şeridi sessizce atlanıyor, sonraki açık bölge işlemi köşede 9 mm malzemeye
    hızlı dalıyordu; ince hilal bölgesinde ofset "halka kapanmadı" hatasıyla planı düşürüyordu.
    """
    p = plan_B()
    k, guv = ustten_kes(p, d, yorumcu, tmp_path)
    assert guv == []
    assert k.ihlal == [], "\n".join(m for _, m in k.ihlal[:5])
    kor = [(85.0, 55.0)]
    X, Y = k.X, k.Y
    assert np.nanmin(np.where(np.hypot(X - kor[0][0], Y - kor[0][1]) < 3.4, k.z, np.nan)) == pytest.approx(
        3, abs=0.2
    )

    def hedef(X, Y):  # konik dipli kör delik ayrı sınandı (sürekli değişen yükseklik)
        return np.where(np.hypot(X - 85, Y - 55) < 3.4 + PAY, np.nan, hedef_B(X, Y))

    parcaya_uyar(k, hedef)


def test_kesilmeyen_kenar_seridi_bildirilir():
    """1.5 mm'lik stok payına Ø16 sığmaz: şerit `Unplanned` olur, sessizce atlanmaz."""
    u = {x.feature: x for x in plan_B().unplanned}
    assert u["opens[0]"].code == "takim_sigmiyor" and "1.5 mm" in u["opens[0]"].detail


# ------------------------------------------------------------------ parça C


@pytest.mark.parametrize("d", LEHCELER)
def test_planlanamayan_cebin_altindaki_delik(d, tmp_path):
    """Cep planlanamadıysa tabanındaki delik cebin üstünden başlar: matkap dolu malzemeye hızlı inmez."""
    lib = ToolLibrary([T16, T10, *MATKAP])
    kati = hole(pocket(block(60, 40, 20), 30, 20, 8, 8, 6), 30, 20, 6.6)
    p = Part(kati.shape)  # kayıtsız: delik tanınır, girişi cep tabanıdır (Z = 14)
    plan = plan_mill(p, Stock(0, 0, -4, 60, 40, 22), lib, "al")
    assert [(u.feature, u.code) for u in plan.unplanned] == [("pockets[0]", "takim_sigmiyor")]
    k, guv = ustten_kes(plan, d, "ref", tmp_path)
    assert guv == []
    assert k.ihlal == [], "\n".join(m for _, m in k.ihlal[:5])


# ------------------------------------------------------------------ ofset


def test_ofset_ince_hilal():
    """İç yarıçapı t* = 0.0606601718 olan hilalde t* + 3e-8 ofseti boştur, t* − 1e-3 ofseti doludur.

    Hilal: |p − (101.5, 71.5)| ≤ 1 ve |p − (100, 70)| ≥ 3; en geniş yeri köşegende 1.5√2 + 1 − 3 = 2t*.
    """
    c1, c2 = np.array([101.5, 71.5]), np.array([100.0, 70.0])
    t = (1.5 * math.sqrt(2) + 1 - 3) / 2
    a = (9 - 1 + 4.5) / (2 * math.sqrt(4.5))  # merkezler doğrusunda ortak kiriş
    h = math.sqrt(9 - a * a)
    u, v = np.array([1, 1]) / math.sqrt(2), np.array([1, -1]) / math.sqrt(2)
    p, q = c2 + a * u + h * v, c2 + a * u - h * v
    hilal = Region(Profile([Arc(p, q, c1, ccw=True), Arc(q, p, c2, ccw=False)]))
    assert offset(hilal, t + 3e-8) == []
    assert len(offset(hilal, t - 1e-3)) == 1


# ------------------------------------------------------------------ simülatörün kendi denetimi


@pytest.mark.parametrize("yorumcu", YORUMCULAR)
@pytest.mark.parametrize(
    "eski,yeni,beklenen",
    [
        ("H11", "H1", "tlo"),  # yanlış takım boyu
        ("Z12. F", "Z11.9 F", "dalma"),  # cep 0.1 mm derin
        ("G83 X10. Y10. Z-2.983", "G83 X10. Y10. Z-0.5", "kalan"),  # delik çıkmıyor
        ("R21.", "R15.", "hizli"),  # matkap R düzlemi malzemenin içinde
        ("S5968 M3", "S5968", "cut_spindle"),  # iş mili durur
    ],
)
def test_simulator_hatayi_yakalar(eski, yeni, beklenen, yorumcu, tmp_path):
    """Programa bilerek hata konur; simülatör her birini yakalamalı (yoksa yeşil test bir şey kanıtlamaz)."""
    p = plan_A(-4.0)
    assert eski in p.gcode(KUTUPHANE, FANUC)[0]
    k, guv = ustten_kes(p, FANUC, yorumcu, tmp_path, lambda s: s.replace(eski, yeni))
    k.z = np.maximum(k.z, 0.0)
    f = karsilastir(k, hedef_A, PAY)
    bulunan = {kod for kod, _ in [*k.ihlal, *guv]}
    bulunan |= {"dalma"} if f.dalma > TOL else set()
    bulunan |= {"kalan"} if f.kalan > TOL else set()
    assert beklenen in bulunan
