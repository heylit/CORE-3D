"""SPEC 29 — planın dolu malzemeye hızlı inmemesi, kalan malzemenin üstünden başlama, boydan delik taşması.

Testler SPEC 29 / 03 / 05 / 27 metninden, sabit arayüzlerden ve istenen davranış tanımından yazıldı;
`cam/plan.py` ve düzeltmenin kod farkı okunmadı. Takımlar Ek A (tests/cam/plan_ek_a.py), malzeme "al".

Beklenen değerlerin kaynağı:
- Hızlı çarpma: SPEC 05 `hizli_carpma` (G0 adımı malzeme kaldırıyor). Plan bunu hiç üretmemeli.
- Şerit: Ω, zarfın r_T + m dışa ofsetidir (§3, m = 1). Adayla zarf kenarı arası w ise takım şeride ancak
  w + r_T + 1 ≥ 2·r_T iken girer: Ø16 için w ≥ 7. w = 3 ve w = 5 şeritleri Ø16'dan artar.
- Kalan malzemenin üstü z_k: planlanamayan alanın z_t'si. Alttaki işlemin ilk pasosu ≥ z_k − a_p, delikte
  R düzlemi ≥ z_k olmalı; son derinlik değişmez.
- Boydan delik: b = breakthrough + h, h = (D/2)/tan(φ/2) (matkap ucu konisinin yüksekliği); stok altıyla
  kısılır (§4). Böylece tam çap parça altını breakthrough kadar geçer.
"""

from __future__ import annotations

import math

import pytest

from cam.features import FaceFeature, Features, HoleFeature, OpenFeature, PocketFeature
from cam.gcode import DrillOp
from cam.model import CamError, Stock, ToolKind, ToolLibrary, Toolpath
from cam.plan import MillOptions, MillPlan, PlannedOp, plan_mill_features
from cam.profile import Profile, Region
from cam.sim import simulate
from geometry.part import Hole
from tests.cam.plan_ek_a import MALZEME, dikdortgen, freze_lib, freze_takimlari, yuvarlak_dikdortgen

E_PARCA = Profile.rectangle(0, 0, 100, 60)
HUCRE = 0.5  # mm, en dar şeridin (3 mm) altıda biri


# ---------------------------------------------------------------- yardımcılar


def stok(pay: float, zmin: float = 0.0) -> Stock:
    """100×60×20 parça; yanlarda `pay`, üstte 2 mm fazlalık."""
    return Stock(-pay, -pay, zmin, 100 + pay, 60 + pay, 22)


def yuz() -> FaceFeature:
    return FaceFeature(z=20.0, depth=2.0, boundary=E_PARCA)


def basamak(w, z_top: float, z_bottom: float) -> OpenFeature:
    """Zarf kenarlarından w = (sol, ön, sağ, arka) kadar içeride dikdörtgen ada."""
    sol, on, sag, arka = w
    ada = Profile.rectangle(sol, on, 100 - sol - sag, 60 - on - arka)
    return OpenFeature(E_PARCA, (ada,), z_top, z_bottom)


def delik(x, y, d, depth, through, z=20.0) -> HoleFeature:
    return HoleFeature(
        Hole(origin=(x, y, z), axis=(0.0, 0.0, -1.0), d=d, depth=depth, through=through), "kayit"
    )


def planla(stock: Stock, faces=(), pockets=(), opens=(), holes=(), lib=None, **kw) -> MillPlan:
    f = Features(faces=tuple(faces), pockets=tuple(pockets), opens=tuple(opens), holes=tuple(holes))
    return plan_mill_features(f, 0.0, stock, lib or freze_lib(), MALZEME, **kw)


def hizli_carpmalar(p: MillPlan, stock: Stock) -> list[tuple[str, float]]:
    r = simulate(p.ops_for(0), stock, cell=HUCRE)
    ops = [o for o in p.ops if o.setup == 0]
    return [(ops[c.op].name, round(c.depth, 3)) for c in r.collisions if c.kind == "hizli_carpma"]


def kodlar(p: MillPlan) -> set[tuple[str, str]]:
    return {(u.feature, u.code) for u in p.unplanned}


def islemler(p: MillPlan, adres: str) -> list[PlannedOp]:
    return [o for o in p.ops if o.feature == adres and o.setup == 0]


def kesme_z(op: PlannedOp) -> list[float]:
    """Kesme hareketlerinin (G1/G2/G3) uç Z'leri, sırayla; ilki ilk pasonun derinliğidir."""
    assert isinstance(op.op, Toolpath)
    return [m.end[2] for m in op.op.moves if m.feed is not None]


def ustten_baslar(op: PlannedOp, z_kalan: float, z_dip: float) -> None:
    z = kesme_z(op)
    assert z[0] >= z_kalan - op.a_p - 1e-9  # ilk paso kalan malzemede en çok a_p derin
    assert min(z) == pytest.approx(z_dip, abs=1e-9)  # son derinlik değişmez


def ucu_acili_lib(phi: float | None, boy8: float = 40.0) -> ToolLibrary:
    """Ek A kütüphanesi; matkaplara φ uç açısı, Ø8 matkaba `boy8` kesici boy."""
    takimlar = freze_takimlari()
    for t in takimlar:
        if t.kind is ToolKind.DRILL:
            t.tip_angle = phi
        if t.id == 11:
            t.flute_length = boy8
    return ToolLibrary(takimlar)


# ---------------------------------------------------------------- 1. takımın sığmadığı kenar şeridi

# (yan pay, üst basamak w, alt basamak w): üstte Ø16 geniş kenarı keser, w ∈ {3, 5} şeritleri kalır;
# alt basamak daha küçük takımla aynı şeritlere girer.
SERITLER = [
    (2.0, (0, 8, 0, 3), (0, 4, 0, 3)),
    (2.0, (3, 5, 0, 12), (0, 5, 0, 0)),
    (5.0, (5, 8, 3, 0), (2.5, 0, 3, 0)),
    (12.0, (5, 3, 8, 8), (2.5, 3, 0, 0)),
]


def serit_plani(pay, ust, alt, **kw) -> tuple[MillPlan, Stock]:
    s = stok(pay)
    return planla(s, faces=[yuz()], opens=[basamak(ust, 20.0, 15.0), basamak(alt, 15.0, 10.0)], **kw), s


@pytest.mark.parametrize("pay, ust, alt", SERITLER)
def test_kenar_seridi_bildirilir(pay, ust, alt):
    p, _ = serit_plani(pay, ust, alt)
    assert "takim_sigmiyor" in {u.code for u in p.unplanned}
    # yalnız şerit planlanamaz: üst basamağın geniş kenarı yine işlenir
    (op, *_) = islemler(p, "opens[0]")
    assert op.tool_id == 1
    assert min(kesme_z(op)) == pytest.approx(15.0, abs=1e-9)


@pytest.mark.parametrize("pay, ust, alt", [*SERITLER, (0.0, (3, 0, 3, 18), (1.5, 0, 1.5, 0))])
def test_kenar_seridine_hizli_girilmez(pay, ust, alt):
    p, s = serit_plani(pay, ust, alt)
    assert islemler(p, "opens[1]")  # alt basamak plandan düşürülerek kaçınılmaz
    assert hizli_carpmalar(p, s) == []


def test_kenar_seridi_strict():
    with pytest.raises(CamError, match="takim_sigmiyor"):
        serit_plani(*SERITLER[0], options=MillOptions(strict=True))


# ---------------------------------------------------------------- 2. üstteki alan planlanamadı


def test_yuz_planlanamazsa_alttakiler_stok_ustunden_baslar():
    """Çene üstü 21 > 20: yüz alma plandan çıkar; cep ve delik üstünde z = 22'ye kadar malzeme var."""
    s = stok(2.0)
    cene = Stock(-10, -12, 0, 110, -2, 21)
    cep = PocketFeature(Region(yuvarlak_dikdortgen(60, 30, 40, 30, 5)), 20.0, 12.0, 5.0)
    p = planla(s, faces=[yuz()], pockets=[cep], holes=[delik(20, 30, 8, 10, False)], fixtures=[cene])
    assert ("faces[0]", "baglama_carpismasi") in kodlar(p)
    ops = islemler(p, "pockets[0]")
    assert [o.kind for o in ops] == ["cep", "cep_kalan"]
    ustten_baslar(ops[0], 22.0, 12.0)
    (d,) = islemler(p, "holes[0]")
    assert isinstance(d.op, DrillOp)
    assert d.op.r >= 22.0
    assert d.op.z == pytest.approx(10.0)
    assert hizli_carpmalar(p, s) == []


def basamakta_cep_ve_delik(s: Stock, **kw) -> MillPlan:
    """Önde 30 mm geniş basamak [15, 20]; tabanında 16×12 cep [8, 15] ve Ø4 × 5 kör delik."""
    cep = PocketFeature(Region(dikdortgen(60, 15, 16, 12)), 15.0, 8.0, 0.0)
    return planla(
        s,
        faces=[yuz()],
        opens=[basamak((0, 30, 0, 0), 20.0, 15.0)],
        pockets=[cep],
        holes=[delik(20, 15, 4, 5, False, z=15.0)],
        **kw,
    )


def test_acik_bolge_planlanamazsa_alttakiler_kalanin_ustunden_baslar():
    """Çene üstü 17: yüz alma (z = 20) geçer, basamak (z = 15) çarpışır; orada z = 20 kalır."""
    s = stok(2.0)
    p = basamakta_cep_ve_delik(s, fixtures=[Stock(-10, -12, 0, 110, -2, 17)])
    assert ("opens[0]", "baglama_carpismasi") in kodlar(p)
    assert islemler(p, "faces[0]")
    ustten_baslar(islemler(p, "pockets[0]")[0], 20.0, 8.0)
    (d,) = islemler(p, "holes[0]")
    assert d.op.r >= 20.0
    assert d.op.z == pytest.approx(10.0)
    assert hizli_carpmalar(p, s) == []


def test_ustteki_alan_planliysa_baslangic_degismez():
    """Üstte malzeme kalmadıysa §3–4 kuralı aynen: cep z_top = 15'ten, delik R = 15 + 1'den başlar."""
    s = stok(0.0)
    p = basamakta_cep_ve_delik(s)
    assert islemler(p, "opens[0]")
    op = islemler(p, "pockets[0]")[0]
    # H = 7, a_p = 3 → 3 eşit paso (SPEC 03): ilk derinlik 15 − 7/3
    assert kesme_z(op)[0] == pytest.approx(15 - 7 / 3, abs=1e-9)
    (d,) = islemler(p, "holes[0]")
    assert d.op.r == pytest.approx(16.0)
    assert hizli_carpmalar(p, s) == []


# ---------------------------------------------------------------- 3. boydan delikte matkap ucu payı


def boydan(zmin: float, lib: ToolLibrary, **kw) -> MillPlan:
    return planla(stok(2.0, zmin), holes=[delik(30, 30, 8, 20, True)], lib=lib, **kw)


@pytest.mark.parametrize(
    "phi, h",
    [
        (90.0, 4.0),  # tan 45° = 1
        (120.0, 4.0 / math.sqrt(3.0)),  # tan 60° = √3
        (118.0, 4.0 / math.tan(math.radians(59.0))),  # standart uç
    ],
)
@pytest.mark.parametrize("breakthrough", [1.0, 0.5, 0.0])
def test_boydan_delik_uc_payi(phi, h, breakthrough):
    p = boydan(-8.0, ucu_acili_lib(phi), options=MillOptions(breakthrough=breakthrough))
    (d,) = islemler(p, "holes[0]")
    assert d.op.z == pytest.approx(-(breakthrough + h), abs=1e-9)
    assert not {n.code for n in p.notes} & {"uc_acisi_yok", "delik_tasma_kisildi"}


def test_boydan_delik_uc_acisi_yok_notu():
    p = boydan(-8.0, ucu_acili_lib(None))
    (d,) = islemler(p, "holes[0]")
    assert d.op.z == pytest.approx(-1.0)  # yalnız breakthrough
    assert ("holes[0]", "uc_acisi_yok") in {(n.feature, n.code) for n in p.notes}


def test_uc_payi_stok_altiyla_kisilir():
    """φ = 90°: istenen b = 5, stok altı −3 → b = 3 ve not (§4)."""
    p = boydan(-3.0, ucu_acili_lib(90.0))
    (d,) = islemler(p, "holes[0]")
    assert d.op.z == pytest.approx(-3.0)
    (n,) = [n for n in p.notes if n.code == "delik_tasma_kisildi"]
    assert n.feature == "holes[0]" and n.value == pytest.approx(3.0)


def test_uc_payi_kesici_boya_sayilir():
    """Stok üstü 22, φ = 90° → z_dip = −5: 27 mm gerekir. 26 mm matkap yetmez, açısız iken (23 mm) yeter."""
    p = boydan(-8.0, ucu_acili_lib(90.0, boy8=26.0))
    assert islemler(p, "holes[0]") == []
    assert ("holes[0]", "kesici_boy_yetmez") in kodlar(p)
    assert islemler(boydan(-8.0, ucu_acili_lib(None, boy8=26.0)), "holes[0]")
    assert islemler(boydan(-8.0, ucu_acili_lib(90.0, boy8=27.0)), "holes[0]")


def test_kor_delik_uc_payi_almaz():
    p = planla(stok(2.0, -8.0), holes=[delik(30, 30, 8, 12, False)], lib=ucu_acili_lib(118.0))
    (d,) = islemler(p, "holes[0]")
    assert d.op.z == pytest.approx(8.0)
