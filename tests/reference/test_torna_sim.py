"""
Torna G-code'unun bağımsız simülatörle doğrulanması (LinuxCNC `rs274` + `torna_sim.Kesit`).

Soru gidiş-dönüş testlerininkinden farklıdır: yazılan METNİ başka bir yorumlayıcı yürütünce
(1) modeldeki hareketler mi çıkar, (2) silindirden istenen parça mı kalır, (3) hızlı hareketler
malzemeden geçer mi? Simülatör sonucu tezgâh doğrulaması değildir: Fanuc'a özgü davranış (G32 hızlanma
boyu, G0 yörüngesi, parametreler) burada sınanmaz.

Beklenen şekiller profillerin kendisidir (el ile verilen koordinatlar). Hücre h; şekil toleransı 2h.
Keskin içbükey köşede burun yarıçapından kalan en büyük kalınlık r·(√2 − 1)'dir (90° köşe).
"""

from __future__ import annotations

import math
import random
from dataclasses import replace

import numpy as np
import pytest

from cam import lathe_ops as op
from cam.gcode import write_lathe
from cam.lathe_ops import TurnCut
from cam.model import CylinderStock, LatheTool, LatheToolKind, MoveType, Tool, ToolKind
from cam.plan_turn import TurnOptions, plan_turn
from cam.profile import Arc, Line, Profile
from cam.torna_ek import DrillCut, lathe_center, lathe_drill, recess_finish, recess_rough
from tests.cam.plan_ek_a import MALZEME, torna_lib
from tests.reference.torna_sim import RS274, Hareket, Kesit, SimError, calistir, canon, fanuc_to_linuxcnc

rs274 = pytest.mark.skipif(RS274 is None, reason="LinuxCNC rs274 kurulu değil")
K = LatheToolKind
H = 0.04  # mm, hücre

TAKIM: dict[int, object] = {t.id: t for t in torna_lib().tools}
TAKIM |= {
    5: Tool(5, "matkap16", ToolKind.DRILL, D=16, flute_length=70, tip_angle=118),
    6: Tool(6, "punta10", ToolKind.DRILL, D=10, flute_length=20, tip_angle=90),
    25: LatheTool(25, "kanal2-sag", K.GROOVE, 0.2, 4, 90, 90, width=2, edge_len=8),
    26: LatheTool(26, "ic-kanal2", K.GROOVE, 0.2, 2, 90, 90, width=2, edge_len=8),
    27: LatheTool(27, "ic-kanal2-sag", K.GROOVE, 0.2, 1, 90, 90, width=2, edge_len=8),
    31: LatheTool(31, "dis60", K.THREAD, 0.1, 8, 60, 60, edge_len=4),
    32: LatheTool(32, "ic-dis60", K.THREAD, 0.1, 6, 60, 60, edge_len=4),
}
KABA = TurnCut(feed=0.2, rpm=2500, css=200, a_p=2)
INCE = TurnCut(feed=0.1, rpm=2500, css=200)
KANAL = TurnCut(feed=0.05, rpm=2000, css=150)


def kesit(s: CylinderStock, h: float = H) -> Kesit:
    return Kesit(s.D, s.zmin, s.zmax, s.d, h)


def noktalar(p: Profile, n: int = 40) -> list[tuple[float, float]]:
    """Profilin çokgeni; yaylar n kirişle (sapma ≤ R/8·(π/2n)² < 1e-3 mm)."""
    out = []
    for s in p.segments:
        ts = np.linspace(0, 1, n + 1)[:-1] if isinstance(s, Arc) else [0.0]
        out += [tuple(map(float, s.point(t))) for t in ts]
    return [*out, tuple(map(float, p.end))]


def dolu_parca(p: Profile, s: CylinderStock) -> list[tuple[float, float]]:
    return [*noktalar(p), (s.zmin, s.D / 2), (s.zmin, 0.0), (0.0, 0.0)]


def yurut(ops, s: CylinderStock, tmp_path, k: Kesit | None = None):
    R = s.D / 2
    return calistir(write_lathe(ops, "M3", (R + 30, 60)), TAKIM, k or kesit(s), tmp_path)


def temiz(sonuc, parca, kalan: float) -> None:
    assert not sonuc.carpma, sonuc.carpma[:5]
    assert not sonuc.durum, sonuc.durum[:5]
    fazla, artan = sonuc.kesit.fark(parca)
    h = sonuc.kesit.h
    assert fazla <= 2 * h, f"parçaya {fazla:.3f} mm girildi"
    assert artan <= kalan + 2 * h, f"{artan:.3f} mm malzeme kaldı"


# ------------------------------------------------------------------ simülatörün kendi testleri

BASLIK = "%\nO0001\nN10 G21 G18 G40 G99 G54\nN20 G0 X100. Z50.\nT0101\nG50 S2500\nG96 S180 M3\n"
UC = {1: LatheTool(1, "uc", K.TURN, 0.8, 3, 93, 55, edge_len=12)}


def test_ceviri_sozcukleri():
    ngc = fanuc_to_linuxcnc(BASLIK + "G0 X24. Z1.\nG1 Z-5. F0.2\nX30.\nG32 Z-9. F1.5\nG1 Z-10.\n")
    assert ngc.splitlines()[-7:] == [
        "T1 M6",
        "G96 D2500 S180 M3",
        "G0 X24. Z1.",
        "G1 Z-5. F0.2",
        "G1 X30. F0.2",
        "G33 Z-9. K1.5",
        "G1 Z-10. F1.5",  # Fanuc'ta F ortak kiplidir: dişten sonra yazılmayan F hatve kalır
    ]


@pytest.mark.parametrize(
    "satir",
    ["G90 X20. Z-5. F0.2", "G28 U0.", "G41 X20.", "G50 X100. Z50.", "T0102", "G76 X20. Z-5.", "G1 X?"],
)
def test_ceviri_bilinmeyeni_reddeder(satir):
    with pytest.raises(SimError, match="satır 8"):
        fanuc_to_linuxcnc(BASLIK + satir)


def test_g50siz_g96_reddedilir():
    with pytest.raises(SimError, match="G50"):
        fanuc_to_linuxcnc("G96 S180 M3")


@rs274
def test_rs274_cap_kipi_ve_yay(tmp_path):
    """El hesabı: X çap; G2 X24→30, Z−10→−13, I3 K0 → merkez (z, x) = (−10, 15), R = 3, −90°."""
    hs = canon(BASLIK + "G0 X24.\nZ1.\nG1 Z-10. F0.2\nG2 X30. Z-13. I3. K0.\nM5\nM30\n%\n", tmp_path)
    yay = hs[-1]
    assert (yay.tur, yay.p0, yay.p1, yay.merkez) == ("yay", (-10, 12), (-13, 15), (-10, 15))
    assert yay.donus == pytest.approx(-math.pi / 2)
    assert (yay.takim, yay.yon, yay.S, yay.sinir, yay.f) == (1, "M3", 180, 2500, 0.2)


@rs274
def test_simulator_hatalari_yakalar(tmp_path):
    """Bilinen kötü programlar: malzemeden hızlı geçiş, fazla dalma, duran iş mili."""
    s = CylinderStock(D=40, zmin=-30, zmax=0)
    parca = [(0, 15), (-10, 15), (-10, 20), (-30, 20), (-30, 0), (0, 0)]
    dogru = BASLIK + "G0 X30.\nZ1.\nG1 Z-10. F0.2\nX42.\nG0 Z50.\nM5\nM30\n%\n"
    temiz(calistir(dogru, UC, kesit(s), tmp_path), parca, 0.8 * (math.sqrt(2) - 1))
    hizli = calistir(dogru.replace("G1 Z-10. F0.2", "G0 Z-10.\nG1 F0.2"), UC, kesit(s), tmp_path)
    assert len(hizli.carpma) == 1
    derin = calistir(dogru.replace("X30.", "X29."), UC, kesit(s), tmp_path)
    assert derin.kesit.fark(parca)[0] == pytest.approx(0.5, abs=2 * H)
    duran = calistir(dogru.replace("G0 X30.", "M5\nG0 X30."), UC, kesit(s), tmp_path)
    assert any("iş mili" in d for d in duran.durum)


# ------------------------------------------------------------------ hareketler modelle aynı


def _esles(ops, hs: list[Hareket]) -> None:
    """Her kesme hareketi: uçlar, merkez, ilerleme, takım ve iş mili modeldeki gibi, aynı sırada."""
    beklenen = []
    for tp in ops:
        p = tp.start
        for m in tp.moves:
            if m.type is not MoveType.RAPID:
                beklenen.append((tp, p, m))
            p = m.end
    kesme = [h for h in hs if h.tur != "hizli"]
    assert len(kesme) == len(beklenen)
    for h, (tp, p, m) in zip(kesme, beklenen, strict=True):
        assert np.allclose(h.p0, (p[2], p[0]), atol=1.2e-3), (h, p)
        assert np.allclose(h.p1, (m.end[2], m.end[0]), atol=1.2e-3), (h, m)
        assert h.f == pytest.approx(m.feed, abs=6e-4)
        assert (h.takim, h.yon) == (tp.tool.id, "M3")
        if tp.css is None:
            assert (h.S, h.sinir) == (round(tp.rpm), 0)
        else:
            assert (h.S, h.sinir) == (round(tp.css), round(tp.rpm))
        dis = isinstance(tp.tool, LatheTool) and tp.tool.kind is K.THREAD
        assert (h.tur == "dis") == dis
        if m.type in (MoveType.ARC_CW, MoveType.ARC_CCW):
            assert h.tur == "yay"
            assert (h.donus > 0) == (m.type is MoveType.ARC_CCW)
            assert np.allclose(h.merkez, (m.center[1], m.center[0]), atol=1e-2)
        else:
            assert h.tur in ("kesme", "dis")


# ------------------------------------------------------------------ parçalar

MIL = Profile(
    [
        Line((0, 10), (-1, 11)),
        Line((-1, 11), (-18, 11)),
        Arc((-18, 11), (-20, 13), (-18, 13), False),  # R2 dolgu
        Line((-20, 13), (-20, 16)),
        Arc((-20, 16), (-22, 18), (-22, 16), True),  # R2 dışbükey
        Line((-22, 18), (-40, 20)),  # koni
        Line((-40, 20), (-40, 25)),
    ],
    False,
)
HAM = CylinderStock(D=50, zmin=-60, zmax=1.5)
ALINMIS = replace(HAM, zmax=0.0)


def mil_ops():
    return [
        op.face(HAM, TAKIM[21], KABA, 0.0),
        op.rough(MIL, ALINMIS, TAKIM[21], KABA, allowance=0.2),
        op.finish(MIL, ALINMIS, TAKIM[22], INCE),
    ]


@rs274
def test_mil_alin_kaba_finis(tmp_path):
    ops = mil_ops()
    s = yurut(ops, HAM, tmp_path)
    _esles(ops, s.hareketler)
    temiz(s, dolu_parca(MIL, HAM), 0.4 * (math.sqrt(2) - 1))


@rs274
@pytest.mark.parametrize("mode", ["tam", "kirma"])
def test_punta_delme_ic_tornalama(mode, tmp_path):
    """Alın, punta, gagalı delme (tam çap 45 mm), iç kaba + finiş, dış kaba + finiş: tek program."""
    boru = replace(ALINMIS, d=16)
    ic = Profile.polygon([(0, 10), (-15, 10), (-15, 8)], closed=False)
    alin, kaba, finis = mil_ops()
    ops = [
        alin,
        lathe_center(ALINMIS, TAKIM[6], DrillCut(0.1, 1200), 0, 6),
        lathe_drill(ALINMIS, TAKIM[5], DrillCut(0.15, 900, peck=12, mode=mode), 0, -45, full_diameter=True),
        op.rough(ic, boru, TAKIM[24], replace(KABA, a_p=1), allowance=0.2, side="ic"),
        op.finish(ic, boru, TAKIM[24], INCE, side="ic"),
        kaba,
        finis,
    ]
    s = yurut(ops, HAM, tmp_path)
    _esles(ops, s.hareketler)
    uc = 8 / math.tan(math.radians(59))  # 118° matkap ucu
    delik = [(-45 - uc, 0), (-45, 8), (-15, 8), (-15, 10)]
    temiz(s, [*noktalar(MIL), (-60, 25), (-60, 0), *delik], 0.4 * (math.sqrt(2) - 1))


@rs274
def test_otomatik_plan(tmp_path):
    """`plan_turn`: kademeli, kanallı mil. Parça z = 0'da biter; arkası (kesme payı) karşılaştırılmaz."""
    p = [(60, 0), (60, 10), (40, 10), (40, 8), (34, 8), (34, 10), (20, 10), (20, 15), (0, 15)]
    ham = CylinderStock(D=32, zmin=-10, zmax=62)
    plan = plan_turn(Profile.polygon(p, closed=False), ham, torna_lib(), MALZEME, TurnOptions(rpm_max=3000))
    assert not plan.unplanned
    ops = [o.op for o in plan.ops]
    s = calistir(plan.gcode("M3", (50, 80)), TAKIM, kesit(ham), tmp_path)
    _esles(ops, s.hareketler)
    arka = s.kesit.z < 0
    s.kesit.dolu[arka] = True
    temiz(s, [*p, (0, 16), (-10, 16), (-10, 0)], 0.4 * (math.sqrt(2) - 1))


@rs274
@pytest.mark.parametrize("W", [2.0, 2.5, 7.3])
@pytest.mark.parametrize("tid,side", [(25, "dis"), (26, "ic"), (27, "ic")])
def test_kanal(tid, side, W, tmp_path):
    s = CylinderStock(D=40, zmin=-30, zmax=0, d=0 if side == "dis" else 20)
    zl, zr = -20.0, -20.0 + W
    if side == "dis":
        parca = [(0, 0), (0, 20), (zr, 20), (zr, 16), (zl, 16), (zl, 20), (-30, 20), (-30, 0)]
        tp = op.groove(s, TAKIM[tid], KANAL, zl, zr, 20, 16)
    else:
        parca = [(0, 10), (0, 20), (-30, 20), (-30, 10), (zl, 10), (zl, 13), (zr, 13), (zr, 10)]
        tp = op.groove(s, TAKIM[tid], KANAL, zl, zr, 10, 13, side="ic")
    r = yurut([tp], s, tmp_path)
    _esles([tp], r.hareketler)
    temiz(r, parca, 0.2 * (math.sqrt(2) - 1))


@rs274
@pytest.mark.parametrize("tid", [23, 25])
def test_profilli_kanal(tid, tmp_path):
    p = Profile(
        [Line((-10, 20), (-12, 17)), Line((-12, 17), (-15, 17)), Arc((-15, 17), (-18, 20), (-15, 20), False)],
        False,
    )
    s = CylinderStock(D=40, zmin=-30, zmax=0)
    ops = [
        recess_rough(p, 20, s, TAKIM[tid], KANAL, allowance=0.2),
        recess_finish(p, 20, s, TAKIM[tid], KANAL, rest_max=0.05),
    ]
    r = yurut(ops, s, tmp_path)
    _esles(ops, r.hareketler)
    temiz(r, [(0, 0), (0, 20), *noktalar(p), (-30, 20), (-30, 0)], 0.05)


def _rastgele_mil(R: random.Random) -> Profile:
    """Önden arkaya büyüyen mil: silindirler arasında omuz, dolgu, dışbükey yay, koni ya da pah."""
    z, x = 0.0, R.choice([5.0, 8.0, 12.0])
    S: list = []

    def ln(z1, x1):
        nonlocal z, x
        S.append(Line((z, x), (z1, x1)))
        z, x = z1, x1

    while z > -33 and x < 20:
        ln(z - R.uniform(3, 9), x)
        d = R.uniform(1.2, 4)
        tur = R.choice(["omuz", "dolgu", "yay", "koni", "pah"])
        if tur == "omuz":
            ln(z, x + d)
        elif tur == "koni":
            ln(z - R.uniform(2, 6), x + d)
        elif tur == "pah":
            ln(z, x + 1)
            ln(z - d, x + d)
        elif tur == "dolgu":
            S.append(Arc((z, x), (z - d, x + d), (z, x + d), False))
            z, x = z - d, x + d
            ln(z, x + 1)
        else:
            ln(z, x + 1)
            S.append(Arc((z, x), (z - d, x + d), (z - d, x), True))
            z, x = z - d, x + d
    ln(z - 3, x)
    ln(z, math.ceil(x) + R.choice([1.0, 3.0, 5.0]))
    return Profile(S, False)


@rs274
@pytest.mark.parametrize("seed", range(12))
def test_rastgele_mil(seed, tmp_path):
    R = random.Random(seed)
    p = _rastgele_mil(R)
    ham = CylinderStock(D=2 * p.end[1], zmin=-60, zmax=R.choice([0.4, 1.2, 3.2]))
    alinmis = replace(ham, zmax=0.0)
    cl, e = R.choice([0.5, 1.0, 2.0]), R.choice([0.3, 0.5, 1.0])
    kaba = replace(KABA, a_p=R.choice([1.0, 1.5, 2.0]), clearance=cl, retract=e)
    ops = [
        op.face(ham, TAKIM[21], kaba, 0.0),
        op.rough(p, alinmis, TAKIM[21], kaba, allowance=R.choice([0.0, 0.2, 0.4])),
        op.finish(p, alinmis, TAKIM[22], replace(INCE, clearance=cl)),
    ]
    s = yurut(ops, ham, tmp_path)
    _esles(ops, s.hareketler)
    temiz(s, dolu_parca(p, ham), 0.4 * (math.sqrt(2) - 1))
