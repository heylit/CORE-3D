"""SPEC AT1 — işlem planında havşa (G82) ve kılavuz (G84) testleri (K1–K7). OCCT gerektirmez.

Testler yalnız AT1 metninden, SPEC 29 testlerinin yardımcılarından (tests/cam/test_plan.py) ve sabit
arayüzlerden (geometry.part.Hole, cam.model.Tool, cam.cevrimler.DwellDrillOp / TapOp, cam.post) yazıldı;
cam/plan.py gövdesi okunmadı.

El hesapları (z_e = 20, giriş üst yüzde, eksen −Z):
- Havşa dalma boyu (koni, tepe açısı φ, düz uç tip_d): yarıçap farkı (csk_d − tip_d)/2, koni yüksekliği
  h = (csk_d − tip_d)/2 · cot(φ/2) = (csk_d − tip_d) / (2·tan(φ/2)); z = z_e − h.
  · Ø12, φ = 90°, tip_d = 0 → h = 12 / (2·1) = 6 → z = 14.
  · Ø10, φ = 82°, tip_d = 2 → h = 8 / (2·tan 41°) = 4 / 0.869287 = 4.601463 → z = 15.398537.
- Kılavuz ucu (AT1 Karar K1: thread_depth tam diş boyu, giriş pahı lead·P eklenir):
  · kör M8 (P = 1.25), lead = 2, thread_depth = 12 → 12 + 2.5 = 14.5 ≤ depth 15 → z_tap = 20 − 14.5 = 5.5.
  · depth = 14 < 14.5 → dis_derinligi_yetmiyor.
  · boydan boya, depth = 20: z_tap = 20 − 20 − 2.5 = −2.5; stok altı −3 → kısılmaz. Stok altı 0 (alt_bosluk 0)
    → AT2 kuralıyla stok tabanına kısılır: z_tap = 0.
- F = S · P (SPEC 04b, S = round(rpm)): M8 → F = S · 1.25, tam eşitlik.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace

import pytest

from cam.cevrimler import DwellDrillOp, TapOp
from cam.gcode import FANUC
from cam.model import CuttingData, Stock, Tool, ToolKind, ToolLibrary, Wcs
from cam.plan import UNPLANNED_CODES, MillOptions, MillPlan, PlannedOp
from tests.cam.plan_ek_a import MALZEME, TUTUCU, freze_lib, freze_takimlari
from tests.cam.test_plan import (
    STOK,
    delik,
    kodlar,
    ozellik,
    ozellik_k8,
    plan,
    yuz,
)

S3 = Stock(-2, -2, -3, 102, 62, 22)  # stok altı −3: boydan boya delik taşabilir
Z_E = 20.0
TOL = 1e-9

# ---------------------------------------------------------------- takımlar (uydurma, Ek A biçiminde)


def havsa_takimi(
    phi: float = 90.0, D: float = 16.0, tip_d: float = 0.0, id: int = 15, name: str = "havsa16"
) -> Tool:
    """CHAMFER: koni boyu (D − tip_d)/2 · cot(φ/2) ≤ kesici boy 20 (φ ≥ 82°, D ≤ 16)."""
    return Tool(
        id=id,
        name=name,
        kind=ToolKind.CHAMFER,
        D=D,
        flute_length=20.0,
        flutes=4,
        stickout=30.0,
        holder=TUTUCU,
        tip_angle=phi,
        tip_d=tip_d,
        cutting={MALZEME: CuttingData(Vc=100, fz=0.05)},
    )


def kilavuz_takimi(
    D: float = 8.0, pitch: float = 1.25, lead: float = 2.0, id: int = 16, name: str = "M8"
) -> Tool:
    """TAP: M8 × 1.25, giriş pahı 2 diş, kesici boy 25."""
    return Tool(
        id=id,
        name=name,
        kind=ToolKind.TAP,
        D=D,
        flute_length=25.0,
        flutes=3,
        stickout=35.0,
        holder=TUTUCU,
        pitch=pitch,
        lead=lead,
        cutting={MALZEME: CuttingData(Vc=10, fz=pitch)},
    )


def uc_acili_matkaplar(phi: float = 118.0) -> list[Tool]:
    """Ek A takımları; matkaplara uç açısı φ verilmiş (Ek A tablosunda yok)."""
    return [replace(t, tip_angle=phi) if t.kind is ToolKind.DRILL else t for t in freze_takimlari()]


def lib_ile(*ekler: Tool) -> ToolLibrary:
    """Ek A kütüphanesi + verilen havşa / kılavuz takımları."""
    return ToolLibrary([*freze_takimlari(), *ekler])


def m8(x=30.0, y=30.0, depth=15.0, through=False, thread_depth=12.0, **kw):
    """M8 dişli delik: kılavuz matkabı Ø6.8 (Ek A T13)."""
    return delik(
        x, y, 6.8, depth, through, thread="M8", thread_d=8.0, pitch=1.25, thread_depth=thread_depth, **kw
    )


def havsali(x=30.0, y=30.0, d=6.6, csk_d=12.0, csk_angle=90.0):
    """Ø6.6 boydan boya, havşalı (Ek A T12)."""
    return delik(x, y, d, 20, True, csk_d=csk_d, csk_angle=csk_angle)


def turden(p: MillPlan, kind: str) -> list[PlannedOp]:
    return [o for o in p.ops if o.kind == kind]


def delik_indisleri(feature: str) -> list[int]:
    """'holes[0]' / 'holes[0, 1]' → [0] / [0, 1]."""
    m = re.fullmatch(r"holes\[([\d,\s]+)\]", feature)
    assert m is not None, feature
    return sorted(int(i) for i in m.group(1).split(","))


# ---------------------------------------------------------------- kodlar


def test_kodlar():
    """§4: yeni kodlar listede; kilavuz_cevrimi_yok geri uyum için kalır."""
    for kod in ("havsa_takimi_yok", "kilavuz_takimi_yok", "dis_derinligi_yetmiyor", "kilavuz_cevrimi_yok"):
        assert kod in UNPLANNED_CODES


# ---------------------------------------------------------------- K1 havşa


def test_K1_havsa_90():
    """Ø12, φ = 90°, tip_d = 0 → z = z_e − 6 (±1e-9); op G82, bekleme varsayılanı 0.2 s."""
    lib = lib_ile(havsa_takimi())
    p = plan(ozellik(holes=[havsali()]), stock=S3, lib=lib)
    (op,) = turden(p, "havsa")
    assert (op.tool_id, op.feature, op.setup) == (15, "holes[0]", 0)
    d = op.op
    assert isinstance(d, DwellDrillOp)
    assert d.kind == "G82"
    assert d.tool.id == 15
    assert d.holes == [(30.0, 30.0)]
    assert d.z == pytest.approx(Z_E - 6.0, abs=TOL)
    assert d.r > Z_E  # R düzlemi girişin üstünde
    assert d.dwell == pytest.approx(0.2, abs=TOL)
    assert MillOptions().csk_dwell == pytest.approx(0.2, abs=TOL)
    d.validate()
    assert p.unplanned == ()


def test_K1_havsa_82_uc_capli():
    """Ø10, φ = 82°, tip_d = 2: h = 4 / tan 41° = 4.6015 (±1e-4)."""
    h = 4.0 / math.tan(math.radians(41.0))
    assert h == pytest.approx(4.6015, abs=1e-4)
    lib = lib_ile(havsa_takimi(phi=82.0, D=12.0, tip_d=2.0))
    p = plan(ozellik(holes=[havsali(csk_d=10.0, csk_angle=82.0)]), stock=S3, lib=lib)
    (op,) = turden(p, "havsa")
    assert op.op.z == pytest.approx(Z_E - h, abs=1e-9)
    assert Z_E - op.op.z == pytest.approx(4.6015, abs=1e-4)


def test_K1_havsa_bekleme_secenegi():
    """MillOptions.csk_dwell op'a aynen geçer."""
    lib = lib_ile(havsa_takimi())
    p = plan(ozellik(holes=[havsali()]), stock=S3, lib=lib, options=MillOptions(csk_dwell=0.5))
    (op,) = turden(p, "havsa")
    assert op.op.dwell == pytest.approx(0.5, abs=TOL)


def test_K1_havsa_aci_toleransi():
    """tip_angle == csk_angle ±1e-6: 5e-7 fark kabul, 1e-5 fark ret."""
    p = plan(ozellik(holes=[havsali()]), stock=S3, lib=lib_ile(havsa_takimi(phi=90.0 + 5e-7)))
    assert len(turden(p, "havsa")) == 1 and p.unplanned == ()
    p = plan(ozellik(holes=[havsali()]), stock=S3, lib=lib_ile(havsa_takimi(phi=90.0 + 1e-5)))
    assert turden(p, "havsa") == []
    assert kodlar(p) == [("holes[0]", "havsa_takimi_yok")]


# ---------------------------------------------------------------- K2 kılavuz


def test_K2_kilavuz_kor():
    """M8, lead 2, thread_depth 12, depth 15 → z_tap = z_e − 14.5; G84, F = S · 1.25 tam."""
    lib = lib_ile(kilavuz_takimi())
    p = plan(ozellik(holes=[m8()]), lib=lib)
    (op,) = turden(p, "kilavuz")
    assert (op.tool_id, op.feature, op.setup) == (16, "holes[0]", 0)
    t = op.op
    assert isinstance(t, TapOp)
    assert t.kind == "G84"
    assert t.tool.id == 16 and t.tool.pitch == 1.25
    assert t.holes == [(30.0, 30.0)]
    assert t.z == pytest.approx(Z_E - 14.5, abs=TOL)
    assert t.r > Z_E
    S = round(t.rpm)
    assert t.feed == S * 1.25  # tam eşitlik (feed_decimals ile yazılabilir olmalı)
    assert round(t.feed, t.feed_decimals) == t.feed
    t.validate()
    # matkap deliği de açılır: Ø6.8 (T13), kılavuzdan önce
    (dr,) = turden(p, "delik")
    assert dr.tool_id == 13
    assert p.ops.index(dr) < p.ops.index(op)
    assert p.unplanned == ()


def test_K2_kilavuz_boydan_boya():
    """Boydan boya M8 × 20, stok altı −3: z_tap = z_e − 20 − 2.5 = −2.5 (kısılmaz).

    Matkaplar 118° uç açılı: Ø6.8 ucu b = min(1 + 3.4/tan 59°, 3) = 3 → z = −3 ≤ −2.5
    (kılavuz delinmiş boyun içinde)."""
    lib = ToolLibrary([*uc_acili_matkaplar(), kilavuz_takimi()])
    p = plan(ozellik(holes=[m8(depth=20.0, through=True)]), stock=S3, lib=lib)
    (op,) = turden(p, "kilavuz")
    assert op.op.z == pytest.approx(-2.5, abs=TOL)


def test_K2_kilavuz_boydan_boya_stok_tabani():
    """Stok altı 0 (alt_bosluk 0): taşma AT2 kuralıyla stok tabanına kısılır → z_tap = 0."""
    lib = lib_ile(kilavuz_takimi())
    p = plan(ozellik(holes=[m8(depth=20.0, through=True)]), stock=STOK, lib=lib)
    (op,) = turden(p, "kilavuz")
    assert op.op.z == pytest.approx(0.0, abs=TOL)


DERIN = pytest.mark.xfail(strict=True, reason="AT1 kodu: kılavuz ucu matkap ucundan derine iniyor")


@pytest.mark.parametrize(
    ("uc_acisi", "stok", "alt_bosluk"),
    [
        pytest.param(None, S3, 0.0, id="ucsuz-stok-3", marks=DERIN),
        pytest.param(118.0, S3, 0.0, id="118-stok-3"),
        pytest.param(None, STOK, 5.0, id="ucsuz-alt_bosluk-5", marks=DERIN),
        pytest.param(118.0, STOK, 5.0, id="118-alt_bosluk-5"),
        pytest.param(None, STOK, 0.0, id="ucsuz-stok-0"),
    ],
)
def test_K2_kilavuz_matkaptan_derine_inmez(uc_acisi, stok, alt_bosluk):
    """Güvenlik: kılavuz ucu aynı deliğin matkap ucundan (z_drill) aşağı inmez; inerse kılavuz delinmemiş
    malzemeye dalar ve kırılır. Boydan boya M8 × 20: z_tap = −2.5 ister; uç açısız matkap yalnız
    breakthrough = 1 mm iner (z = −1). Plan ya kılavuzu z_drill'e kısar ya da kılavuzu planlamaz (gerekçeyle);
    hangisi olacağı SPEC'te yok, test ikisini de kabul eder."""
    ts = [replace(t, tip_angle=uc_acisi) if t.kind is ToolKind.DRILL else t for t in freze_takimlari()]
    lib = ToolLibrary([*ts, kilavuz_takimi()])
    p = plan(
        ozellik(holes=[m8(depth=20.0, through=True)]),
        stock=stok,
        lib=lib,
        options=MillOptions(alt_bosluk=alt_bosluk),
    )
    (dr,) = [o for o in p.ops if o.kind == "delik" and o.feature == "holes[0]"]
    kl = [o for o in p.ops if o.kind == "kilavuz" and o.feature == "holes[0]"]
    if kl:
        assert kl[0].op.z >= dr.op.z - TOL
    else:
        assert any(u.feature == "holes[0]" for u in p.unplanned)


# ---------------------------------------------------------------- K3 diş derinliği


def test_K3_dis_derinligi_yetmiyor():
    """depth = 14 < 12 + 2.5 → dis_derinligi_yetmiyor, kılavuz op'u yok."""
    lib = lib_ile(kilavuz_takimi())
    p = plan(ozellik(holes=[m8(depth=14.0)]), lib=lib)
    assert turden(p, "kilavuz") == []
    assert kodlar(p) == [("holes[0]", "dis_derinligi_yetmiyor")]


def test_K3_sinir_tam_esit():
    """depth = 14.5 = thread_depth + lead·P → kabul, z_tap = z_e − 14.5 (dibe kadar)."""
    lib = lib_ile(kilavuz_takimi())
    p = plan(ozellik(holes=[m8(depth=14.5)]), lib=lib)
    (op,) = turden(p, "kilavuz")
    assert op.op.z == pytest.approx(Z_E - 14.5, abs=TOL)
    assert p.unplanned == ()


# ---------------------------------------------------------------- K4 uygun takım yok


@pytest.mark.parametrize(
    "takim",
    [
        pytest.param(None, id="kilavuz-yok"),
        pytest.param(kilavuz_takimi(pitch=1.0), id="hatve-1.0"),
        pytest.param(kilavuz_takimi(D=10.0, pitch=1.25), id="cap-10"),
    ],
)
def test_K4_kilavuz_takimi_yok(takim):
    """Hatve ya da çap uymayan (ya da hiç olmayan) kılavuz → kilavuz_takimi_yok; Ø6.8 deliği yine açılır."""
    lib = lib_ile(takim) if takim is not None else freze_lib()
    p = plan(ozellik(holes=[m8()]), lib=lib)
    assert turden(p, "kilavuz") == []
    assert [(o.kind, o.tool_id) for o in turden(p, "delik")] == [("delik", 13)]
    assert kodlar(p) == [("holes[0]", "kilavuz_takimi_yok")]


@pytest.mark.parametrize(
    "takim",
    [
        pytest.param(havsa_takimi(phi=82.0), id="aci-82"),
        pytest.param(havsa_takimi(D=10.0), id="D-kucuk"),
        pytest.param(havsa_takimi(tip_d=7.0), id="tip_d-buyuk"),
    ],
)
def test_K4_havsa_takimi_yok(takim):
    """φ uyuşmayan, D < csk_d ya da tip_d ≥ d olan havşa → havsa_takimi_yok; delik yine açılır.

    Main'de de geçer (bugün her havşa reddedilir): AT1 kodu seçimi gevşetirse kırmızıya döner."""
    p = plan(ozellik(holes=[havsali()]), stock=S3, lib=lib_ile(takim))
    assert turden(p, "havsa") == []
    assert [(o.kind, o.tool_id) for o in turden(p, "delik")] == [("delik", 12)]
    assert kodlar(p) == [("holes[0]", "havsa_takimi_yok")]


# ---------------------------------------------------------------- K5 sıra ve gruplama


def test_K5_sira_ve_gruplama():
    """Havşalı M8 iki delik + düz Ø8: her delikte delik < havsa < kilavuz; aynı takımlı delikler tek op."""
    lib = lib_ile(havsa_takimi(), kilavuz_takimi())
    holes = [
        m8(20, 20, csk_d=10.0, csk_angle=90.0),
        m8(80, 40, csk_d=10.0, csk_angle=90.0),
        delik(50, 30, 8, 20, True),
    ]
    p = plan(ozellik(holes=holes), stock=S3, lib=lib)
    assert p.unplanned == ()

    (hv,) = turden(p, "havsa")
    (kl,) = turden(p, "kilavuz")
    assert delik_indisleri(hv.feature) == [0, 1]
    assert delik_indisleri(kl.feature) == [0, 1]
    assert sorted(hv.op.holes) == [(20.0, 20.0), (80.0, 40.0)]
    assert sorted(kl.op.holes) == [(20.0, 20.0), (80.0, 40.0)]
    # havşa Ø10, φ = 90°, tip_d = 0 → h = 5
    assert hv.op.z == pytest.approx(Z_E - 5.0, abs=TOL)

    for i in range(3):
        sira = {
            o.kind: k
            for k, o in enumerate(p.ops)
            if o.feature.startswith("holes[") and i in delik_indisleri(o.feature)
        }
        assert "delik" in sira
        if i < 2:
            assert sira["delik"] < sira["havsa"] < sira["kilavuz"]
        else:
            assert "havsa" not in sira and "kilavuz" not in sira
    # SPEC 29 ad kuralı yeni op'larda da geçerli
    assert [o.name for o in p.ops] == [f"{k + 1:02d}-{o.kind}-T{o.tool_id}" for k, o in enumerate(p.ops)]


# ---------------------------------------------------------------- K6 uçtan uca (Fanuc)


FANUC_M = "ORNEK-FANUC-DIK"
# iş sıfırı makinede (0, 0, −200): örnek profilin Z kursu içinde (tests/cam/test_post_iso.py)
Z_KAYMA = -200.0


def engelli_ozellikleri():
    """`tezgah.ekranlar._plan_ornekler.plan_engelli` özelliklerinin kopyası ([web] eki gerektirmesin)."""
    from cam.features import FaceFeature, Features, PocketFeature
    from cam.profile import Profile, Region

    s, c = math.sin(math.radians(30)), math.cos(math.radians(30))
    return Features(
        faces=(FaceFeature(z=20.0, depth=2.0, boundary=Profile.rectangle(0, 0, 100, 60)),),
        pockets=(PocketFeature(Region(Profile.rectangle(42, 24, 16, 12)), 12.0, 8.0, 0.0),),
        opens=(),
        holes=(
            delik(15, 15, 8, 20, True),
            delik(85, 15, 4, 15, False),
            delik(15, 45, 6.6, 20, True, cbore_d=11.0, cbore_depth=6.4),
            delik(85, 45, 6.6, 20, True, csk_d=12.0, csk_angle=90.0),
            m8(28, 30),
            delik(72, 30, 8, 10, False, axis=(s, 0.0, -c)),
            delik(50, 52, 5, 10, False),
        ),
    )


def _ornek_ozellikleri(kaynak: str):
    if kaynak == "kopya":
        return engelli_ozellikleri(), Stock(-2, -2, 0, 102, 62, 22)
    po = pytest.importorskip("tezgah.ekranlar._plan_ornekler", reason="tezgah [web] eki yok")
    g = po.plan_engelli()
    return g.features, g.stok


@pytest.mark.parametrize("kaynak", ["kopya", "ornek"])
def test_K6_fanuc_gidis_donus_ve_simulasyon(kaynak):
    """Havşalı + M8 delikli blok: Fanuc post → read_program; havşa / kılavuz dipleri okunur;
    okunan yollar simülasyonda (SPEC 05) çarpışmasız."""
    from cam.post import builtin_machines, post, read_program
    from cam.sim.simulate import simulate

    features, stok = _ornek_ozellikleri(kaynak)
    lib = lib_ile(havsa_takimi(), kilavuz_takimi())
    # ORNEK-FANUC-DIK devir sınırı 10000: plan devri buna göre kısılır (SPEC 14 n_max)
    p = plan(features, stock=stok, lib=lib, options=MillOptions(n_max=10_000))
    hv = turden(p, "havsa")
    kl = turden(p, "kilavuz")
    assert len(hv) == 1 and len(kl) == 1
    assert hv[0].op.z == pytest.approx(Z_E - 6.0, abs=TOL)
    assert kl[0].op.z == pytest.approx(Z_E - 14.5, abs=TOL)
    # örnekte kalan iki gerekçe: eğimli ve Ø5 delik (havşa / kılavuz artık planlanır)
    assert {u.code for u in p.unplanned} == {"ustten_erisilemez", "takim_yok"}

    m = builtin_machines()[FANUC_M]
    setup = replace(p.setups[0], wcs=Wcs("G54", (0.0, 0.0, Z_KAYMA)))
    ops = p.ops_for(0)
    text = post(ops, m, setup)
    satirlar = text.splitlines()
    assert any("G82" in s for s in satirlar)
    assert any("G84" in s for s in satirlar)

    tools = {o.tool.id: o.tool for o in ops}
    yollar = read_program(text, m, tools)
    eps = 0.5 * 10.0 ** (-m.decimals) + 1e-9
    for o in (hv[0], kl[0]):
        z_min = min(mv.end[2] for tp in yollar if tp.tool.id == o.tool_id for mv in tp.moves)
        assert z_min == pytest.approx(o.op.z, abs=eps)

    sonuc = simulate(yollar, stok)
    # Örneğin cebi elle kurulmuş ([8, 12], üstü boş varsayılır, kutu stokta dolu): cep yolunun hızlı
    # hareketleri stokta çarpışma sayılır; AT1'le ilgisizdir. Denetim delik, havşa ve kılavuz yollarında.
    delik_takimlari = {o.tool_id for o in p.ops if o.kind in ("delik", "havsa", "kilavuz")}
    assert {15, 16} <= delik_takimlari
    assert [c for c in sonuc.collisions if yollar[c.op].tool.id in delik_takimlari] == []


# ---------------------------------------------------------------- K7 değişmezlik


def test_K7_havsasiz_disiz_degismez():
    """Havşasız / dişsiz parçada kütüphaneye havşa + kılavuz eklemek planı ve G-code'u değiştirmez."""
    a_lib = freze_lib()
    b_lib = lib_ile(havsa_takimi(), kilavuz_takimi())
    a = plan(ozellik_k8(), lib=a_lib)
    b = plan(ozellik_k8(), lib=b_lib)
    assert a.summary() == b.summary()
    assert [(u.feature, u.code) for u in a.unplanned] == [(u.feature, u.code) for u in b.unplanned]
    assert a.gcode(a_lib, FANUC) == b.gcode(b_lib, FANUC)
    assert all(o.kind not in ("havsa", "kilavuz") for o in b.ops)


def test_K7_kilavuz_cevrimi_yok_uretilmez():
    """§4: hiçbir durumda kilavuz_cevrimi_yok üretilmez (takım yok, hatve uymuyor, derinlik yetmiyor)."""
    durumlar = [
        (freze_lib(), m8()),
        (lib_ile(kilavuz_takimi(pitch=1.0)), m8()),
        (lib_ile(kilavuz_takimi()), m8(depth=14.0)),
        (lib_ile(kilavuz_takimi()), m8()),
    ]
    for lib, h in durumlar:
        p = plan(ozellik(faces=[yuz()], holes=[h]), lib=lib)
        assert "kilavuz_cevrimi_yok" not in {u.code for u in p.unplanned}
