"""SPEC AT2 — boydan boya delikte alt boşluk (`MillOptions.alt_bosluk`), K1–K5.

Testler yalnızca SPEC AT2 metninden ve SPEC 29 testlerinin kullandığı sabit imzalardan
(`plan_mill_features`, `MillOptions`, `PlanNote`, `DrillOp`, `cam.gcode.write`) yazıldı.
OCCT gerektirmez: özellikler elle kurulur. Takımlar Ek A (tests/cam/plan_ek_a.py); Ø6,6 matkaba
(T12) burada φ = 118° uç açısı verilir.

El hesapları (z_e = 20, depth = 20, parça tabanı = stok tabanı = 0, breakthrough = 1):
- L_uç = (D/2)/tan(φ/2) = 3,3 / tan 59° = 1,982845; b_tam = 1 + L_uç = 2,982845.
- b = min(b_tam, z_e − depth − (stock.zmin − alt_bosluk)) = min(2,982845, alt_bosluk).
- z_dip = z_e − depth − b = −b; stok altına inilen = stock.zmin − z_dip = b.
  alt_bosluk = 3   → b = 2,982845, z = −2,982845, `delik_tasma_kisildi` yok, `alt_bosluk_kullanildi` = b.
  alt_bosluk = 1,5 → b = 1,5, z = −1,5, `delik_tasma_kisildi` = 1,5 (1,5 < L_uç → "tam çapa açılmaz"),
                     `alt_bosluk_kullanildi` = 1,5.
  alt_bosluk = 0   → b = 0, z = 0, yalnız `delik_tasma_kisildi` = 0 (mevcut davranış).
- Kör delik (depth 10): z = 10, alt_bosluk'tan bağımsız.

Yorum (SPEC K1 "not yok"): K1'deki "not yok" `delik_tasma_kisildi` için okundu; Kapsam 3 gereği
`alt_bosluk > 0` iken taşan delikte `alt_bosluk_kullanildi` notu beklenir.

Kapsam 5 (stok altı dalma `alt_bosluk` içinde serbest, daha derini çarpışma) bağlama denetimi
`cam.setups.check_setup(..., *, alt_bosluk)` üzerinden doğrudan sınanır: K1 planının delik op'u (z = −2,98)
alt_bosluk = 3 ile geçer, 2,5 ile (−2,98 < −2,5) ve 0 ile `CamError` verir.
"""

from __future__ import annotations

import dataclasses
import math

import pytest

from cam.features import FaceFeature, Features, HoleFeature
from cam.gcode import FANUC, DrillOp, write
from cam.model import CamError, Stock, ToolLibrary
from cam.plan import MillOptions, MillPlan, plan_mill_features
from cam.profile import Profile
from cam.setups import check_setup
from geometry.part import Hole
from tests.cam.plan_ek_a import MALZEME, freze_takimlari

ASAGI = (0.0, 0.0, -1.0)
STOK = Stock(-2, -2, 0, 102, 62, 22)  # stok tabanı = parça tabanı = 0
PHI = 118.0
L_UC = 3.3 / math.tan(math.radians(PHI / 2))
B_TAM = 1.0 + L_UC


def lib_uclu() -> ToolLibrary:
    """Ek A; T12 (Ø6,6 matkap) φ = 118° uç açılı."""
    return ToolLibrary(
        [dataclasses.replace(t, tip_angle=PHI) if t.id == 12 else t for t in freze_takimlari()]
    )


def delik(d: float, depth: float, through: bool, x: float = 30.0, y: float = 30.0) -> HoleFeature:
    return HoleFeature(Hole(origin=(x, y, 20.0), axis=ASAGI, d=d, depth=depth, through=through), "kayit")


def ozellik(holes=(), faces=()) -> Features:
    return Features(faces=tuple(faces), pockets=(), opens=(), holes=tuple(holes))


def plan(features: Features, alt_bosluk: float | None, lib: ToolLibrary | None = None) -> MillPlan:
    o = MillOptions() if alt_bosluk is None else MillOptions(alt_bosluk=alt_bosluk)
    return plan_mill_features(features, 0.0, STOK, lib or lib_uclu(), MALZEME, options=o)


def delik_op(p: MillPlan) -> DrillOp:
    (op,) = [o for o in p.ops if o.kind == "delik"]
    assert isinstance(op.op, DrillOp)
    return op.op


def not_(p: MillPlan, code: str, feature: str = "holes[0]"):
    bul = [n for n in p.notes if n.feature == feature and n.code == code]
    assert len(bul) <= 1
    return bul[0] if bul else None


def gcode(p: MillPlan) -> list[str]:
    return [write(p.ops_for(i), FANUC, program_no=1 + i, setup=s) for i, s in enumerate(p.setups)]


def test_el_hesabi_uc_konisi():
    """El hesabının kendisi (SPEC K1 sayıları): L_uç = 1,98284, b_tam = 2,98284."""
    assert L_UC == pytest.approx(1.98284, abs=1e-5)
    assert B_TAM == pytest.approx(2.98284, abs=1e-5)


# ---------------------------------------------------------------- K1


def test_k1_bosluk_yeterli_tam_tasma():
    p = plan(ozellik(holes=[delik(6.6, 20, True)]), alt_bosluk=3.0)
    d = delik_op(p)
    assert d.tool.id == 12
    assert d.z == pytest.approx(-B_TAM, abs=1e-5)
    assert not_(p, "delik_tasma_kisildi") is None
    n = not_(p, "alt_bosluk_kullanildi")
    assert n is not None
    assert n.value == pytest.approx(B_TAM, abs=1e-5)


# ---------------------------------------------------------------- K2


def test_k2_bosluk_yetersiz_kisilir():
    p = plan(ozellik(holes=[delik(6.6, 20, True)]), alt_bosluk=1.5)
    d = delik_op(p)
    assert d.z == pytest.approx(-1.5, abs=1e-9)
    k = not_(p, "delik_tasma_kisildi")
    assert k is not None
    assert k.value == pytest.approx(1.5, abs=1e-9)
    assert "tam çapa açılmaz" in k.detail  # uç konisi 1,98 > 1,5
    n = not_(p, "alt_bosluk_kullanildi")
    assert n is not None
    assert n.value == pytest.approx(1.5, abs=1e-9)


# ---------------------------------------------------------------- K3


def test_k3_sifir_mevcut_davranis():
    p = plan(ozellik(holes=[delik(6.6, 20, True)]), alt_bosluk=0.0)
    d = delik_op(p)
    assert d.z == pytest.approx(0.0, abs=1e-12)
    k = not_(p, "delik_tasma_kisildi")
    assert k is not None
    assert k.value == pytest.approx(0.0, abs=1e-12)
    assert "tam çapa açılmaz" in k.detail
    assert not_(p, "alt_bosluk_kullanildi") is None


@pytest.mark.parametrize("lib", [None, "ek_a"], ids=["uclu", "ek_a"])
def test_k3_sifir_varsayilanla_bayt_bayt_ayni(lib):
    """alt_bosluk = 0 açıkça verilince plan ve G-code varsayılan seçeneklerle birebir aynı."""
    L = ToolLibrary(freze_takimlari()) if lib == "ek_a" else lib_uclu()
    F = ozellik(
        faces=[FaceFeature(z=20.0, depth=2.0, boundary=Profile.rectangle(0, 0, 100, 60))],
        holes=[delik(6.6, 20, True), delik(8, 20, True, x=70.0), delik(6.6, 10, False, y=45.0)],
    )
    a = plan(F, alt_bosluk=None, lib=L)
    b = plan(F, alt_bosluk=0.0, lib=L)
    assert MillOptions().alt_bosluk == 0.0
    assert a.notes == b.notes
    assert a.unplanned == b.unplanned
    assert [(o.kind, o.tool_id, o.feature, o.setup) for o in a.ops] == [
        (o.kind, o.tool_id, o.feature, o.setup) for o in b.ops
    ]
    assert gcode(a) == gcode(b)


# ---------------------------------------------------------------- K4


@pytest.mark.parametrize("deger", [-1.0, math.nan, math.inf, -math.inf], ids=["-1", "nan", "inf", "-inf"])
def test_k4_gecersiz_alt_bosluk(deger):
    with pytest.raises(CamError):
        plan(ozellik(holes=[delik(6.6, 20, True)]), alt_bosluk=deger)


# ---------------------------------------------------------------- K5


@pytest.mark.parametrize("alt", [1.5, 3.0, 50.0])
def test_k5_kor_delik_etkilenmez(alt):
    F = ozellik(holes=[delik(6.6, 10, False)])
    a = plan(F, alt_bosluk=0.0)
    b = plan(F, alt_bosluk=alt)
    assert delik_op(b).z == pytest.approx(10.0, abs=1e-12)
    assert delik_op(a) == delik_op(b)
    assert a.notes == b.notes
    assert not_(b, "alt_bosluk_kullanildi") is None
    assert gcode(a) == gcode(b)


# ---------------------------------------------------------------- Kapsam 5


@pytest.mark.parametrize("alt,gecer", [(3.0, True), (B_TAM + 1e-6, True), (2.5, False), (0.0, False)])
def test_kapsam5_baglama_denetimi_alt_bosluk(alt, gecer):
    p = plan(ozellik(holes=[delik(6.6, 20, True)]), alt_bosluk=3.0)
    ops = p.ops_for(0)
    assert delik_op(p).z == pytest.approx(-B_TAM, abs=1e-5)
    if gecer:
        check_setup(p.setups[0], ops, alt_bosluk=alt)
    else:
        with pytest.raises(CamError):
            check_setup(p.setups[0], ops, alt_bosluk=alt)
