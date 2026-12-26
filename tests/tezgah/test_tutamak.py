"""SPEC 62 §4 ve Karar 5 — ölçü tutamakları (konum, yön, çarpan) ve sürüklenen değerin yazılması.

Yalnız SPEC 62 ve `tezgah/tutamak.py` iskeletinin açıklamalarından yazıldı; gövde okunmadı. Beklenen konumlar
flanşın elle okunan ölçülerindendir: plaka 100 × 70 × 12; cep köşeleri (32, 23)–(68, 47); ilk delik (12, 12).
"""

from __future__ import annotations

import copy
import json
import math

import numpy as np
import pytest

pytest.importorskip("build123d", reason='build123d kurulu değil (pip install -e ".[cad]")')

from geometry.part import GeometryError  # noqa: E402
from sketch.model import Circle, Constraint, Line, Plane, Point, Sketch  # noqa: E402
from sketch.model import ConstraintType as CT  # noqa: E402
from tests.tezgah import deneyim_ornekleri as do  # noqa: E402
from tests.tezgah import model_ornekler as mo  # noqa: E402
from tezgah.artimli import Onbellek  # noqa: E402
from tezgah.modelleme import insa  # noqa: E402
from tezgah.tutamak import Tutamak, surukle, tutamak_json, tutamaklar  # noqa: E402

pytestmark = pytest.mark.occt


def denetle(t: Tutamak, adim, olcu, deger, taban, yon, carpan, parametre=None) -> None:
    assert (t.adim, t.olcu) == (adim, olcu)
    assert t.deger == pytest.approx(deger, abs=1e-9)
    assert tuple(t.taban) == pytest.approx(taban, abs=1e-9)
    assert tuple(t.yon) == pytest.approx(yon, abs=1e-12)
    assert t.carpan == pytest.approx(carpan, abs=1e-12)
    assert t.parametre == parametre
    assert t.kilit is None
    assert isinstance(t.etiket, str) and t.etiket.strip()


def uc(t: Tutamak) -> np.ndarray:
    """Dünya konumu = taban + yon · (carpan · deger)."""
    return np.array(t.taban) + np.array(t.yon) * (t.carpan * t.deger)


# --- konumlar: flanş -----------------------------------------------------------------------------------


def test_plaka_eskizi_boy_olculeri():
    """length: taban = p0, yon = p0 → p1. alt: a → b (+x), sağ: b → c (+y)."""
    t = tutamaklar(do.flans(), 1)
    assert len(t) == 2
    denetle(t[0], "plaka_eskizi", "olculer/4", 100.0, (0, 0, 0), (1, 0, 0), 1.0, "genislik")
    denetle(t[1], "plaka_eskizi", "olculer/5", 70.0, (100, 0, 0), (0, 1, 0), 1.0, "boy")


def test_boy_olculeri_cozulmus_eskizden():
    """Taban çözülmüş eskizdendir: genislik 90 olunca sağ kenarın tabanı (90, 0, 0)."""
    t = tutamaklar(do.flans(genislik=90), 1)
    denetle(t[1], "plaka_eskizi", "olculer/5", 70.0, (90, 0, 0), (0, 1, 0), 1.0, "boy")


def test_plaka_ekstruzyonu():
    (t,) = tutamaklar(do.flans(), 2)
    denetle(t, "plaka", "mesafe", 12.0, (50, 35, 0), (0, 0, 1), 1.0, "kalinlik")


def test_cep_derinligi():
    """kes: taban üst yüzde, yön malzemeye doğru (−normal); uç cep tabanında (z = 12 − 8)."""
    (t,) = tutamaklar(do.flans(), 4)
    denetle(t, "cep", "mesafe", 8.0, (50, 35, 12), (0, 0, -1), 1.0, "cep_derinligi")
    assert uc(t) == pytest.approx([50, 35, 4], abs=1e-9)


def test_boydan_boya_delikte_yalniz_cap():
    """k verilmezse son adım. Uç delik kenarında: x = 12 + 6.6/2."""
    (t,) = tutamaklar(do.flans())
    denetle(t, "delikler", "d", 6.6, (12, 12, 12), (1, 0, 0), 0.5)
    assert uc(t) == pytest.approx([15.3, 12, 12], abs=1e-9)
    assert tutamaklar(do.flans(), 6) == [t]


def test_kor_delik_cap_ve_derinlik():
    t = tutamaklar(do.delik_ekle(do.flans(), 9.0, 5.0))
    assert len(t) == 2
    denetle(t[0], "komut_1", "d", 9.0, (50, 10, 12), (1, 0, 0), 0.5)
    denetle(t[1], "komut_1", "derinlik", 5.0, (50, 10, 12), (0, 0, -1), 1.0)
    assert t[0].etiket != t[1].etiket


def test_olcusuz_eskiz_tutamaksiz():
    assert tutamaklar(do.flans(), 5) == []  # yalnız sabit noktalar


# --- konumlar: yön, çarpan, düzlem ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "yon, isaret, carpan, zmin, zmax",
    [("ileri", 1, 1.0, 0, 10), ("geri", -1, 1.0, -10, 0), ("simetrik", 1, 0.5, -5, 5)],
)
def test_yeni_govde_yonleri(yon, isaret, carpan, zmin, zmax):
    """Uç, gövdenin sürüklenen yüzünde olmalı (katının kutusundan bağımsız denetim)."""
    m = mo.plaka()
    m["adimlar"][1]["yon"] = yon
    (t,) = tutamaklar(m)
    denetle(t, "x1", "mesafe", 10.0, (20, 15, 0), (0, 0, isaret), carpan, "kalinlik")
    lo, hi = insa(m)[0].bbox
    assert (lo[2], hi[2]) == pytest.approx((zmin, zmax), abs=1e-6)
    assert uc(t)[2] == pytest.approx(zmax if isaret > 0 else zmin, abs=1e-9)


def test_ekle_ve_ters_kes_yonu():
    """ekle → +normal; kes + "geri" → +normal (plaka içindeki düzlemden yukarı keser). Eskizler x eksenine
    göre bakışık: taban her durumda y = 0'dadır."""
    e = mo.dikdortgen_eskiz(10.0, -3.0, 10.0, 6.0)
    govde = [
        mo.eskiz_adimi("e1", mo.dikdortgen_eskiz(0.0, -15.0, 40.0, 30.0), {"tur": "XY", "ofset": 0}),
        mo.ekstruzyon_adimi("x1", "e1", 10.0),
    ]
    for z, mesafe, ek in ((10, 4.0, {"islem": "ekle"}), (7, 3.0, {"islem": "kes", "yon": "geri"})):
        m = mo.model(
            [
                *govde,
                mo.eskiz_adimi("e2", e, {"tur": "XY", "ofset": z}),
                mo.ekstruzyon_adimi("x2", "e2", mesafe, **ek),
            ]
        )
        (t,) = tutamaklar(m)
        denetle(t, "x2", "mesafe", mesafe, (15, 0, z), (0, 0, 1), 1.0)


def test_boydan_boya_kesimde_tutamak_yok():
    m = do.flans()
    m["adimlar"][3]["bitis"] = "boydan_boya"
    assert tutamaklar(m, 4) == []


@pytest.mark.parametrize("ad", ["XZ", "YZ"])
def test_baska_duzlem(ad):
    """Eskiz düzlemindeki (20, 15) noktası ve düzlemin normali, düzlemin kendi ekseninden."""
    pl = getattr(Plane, ad)()
    n = np.array(pl.normal, dtype=float)
    m = mo.model(
        [
            mo.eskiz_adimi(
                "e1", mo.dikdortgen_eskiz(0.0, 0.0, 40.0, 30.0, plane=pl), {"tur": ad, "ofset": 3}
            ),
            mo.ekstruzyon_adimi("x1", "e1", 10.0),
        ]
    )
    (t,) = tutamaklar(m)
    taban = np.array(pl.to_world((20.0, 15.0)), dtype=float) + 3 * n
    denetle(t, "x1", "mesafe", 10.0, tuple(taban), tuple(n), 1.0)


def test_taban_kose_ortalamasi():
    """L profil: köşelerin ortalaması (100/6, 80/6); alan merkezi (15, 11.67…) değildir."""
    P = {"a": (0, 0), "b": (40, 0), "c": (40, 10), "d": (10, 10), "e": (10, 30), "f": (0, 30)}
    ad = list(P)
    sk = Sketch(
        plane=Plane.XY(),
        points={k: Point(float(x), float(y), fixed=True) for k, (x, y) in P.items()},
        entities={f"l{i}": Line(ad[i], ad[(i + 1) % 6]) for i in range(6)},
        constraints=[],
    )
    m = mo.model([mo.eskiz_adimi("e1", sk, {"tur": "XY", "ofset": 0}), mo.ekstruzyon_adimi("x1", "e1", 5.0)])
    (t,) = tutamaklar(m)
    denetle(t, "x1", "mesafe", 5.0, (100 / 6, 80 / 6, 0), (0, 0, 1), 1.0)


@pytest.mark.parametrize("tur, deger, carpan", [(CT.RADIUS, 6.0, 1.0), (CT.DIAMETER, 12.0, 0.5)])
def test_daire_olculeri(tur, deger, carpan):
    """Yarıçap ve çap tutamağının ucu aynı yerde, daire üstünde: (20 + 6, 15)."""
    sk = Sketch(
        plane=Plane.XY(),
        points={"m": Point(20.0, 15.0, fixed=True)},
        entities={"o": Circle("m", 6.0)},
        constraints=[Constraint(tur, ("o",), deger)],
    )
    m = mo.model([mo.eskiz_adimi("e1", sk, {"tur": "XY", "ofset": 0}, {0: deger})])
    (t,) = tutamaklar(m)
    denetle(t, "e1", "olculer/0", deger, (20, 15, 0), (1, 0, 0), carpan)
    assert uc(t) == pytest.approx([26, 15, 0], abs=1e-9)


def test_diger_olcu_turlerinin_tutamagi_yok():
    sk = mo.dikdortgen_eskiz(0.0, 0.0, 40.0, 30.0, tam=False)
    sk.constraints.append(Constraint(CT.VDISTANCE, ("b", "c"), 30.0))
    m = mo.model([mo.eskiz_adimi("e1", sk, {"tur": "XY", "ofset": 0}, {4: 40.0, 5: 30.0})])
    assert [t.olcu for t in tutamaklar(m)] == ["olculer/4"]


# --- parametre zinciri ve kilit ------------------------------------------------------------------------


@pytest.mark.parametrize("ifade", ["=derinlik", "derinlik", " = derinlik "])
def test_parametre_adi(ifade):
    m = do.flans(derinlik=6)
    m["adimlar"][3]["mesafe"] = ifade
    (t,) = tutamaklar(m, 4)
    assert (t.deger, t.parametre, t.kilit) == (6.0, "derinlik", None)


def test_parametre_zinciri():
    m = do.flans(cep_derinligi="=ara", ara="son", son=6)
    (t,) = tutamaklar(m, 4)
    assert (t.deger, t.parametre, t.kilit) == (6.0, "son", None)
    y, d = surukle(m, "cep", "mesafe", 7.5)
    assert d == {"tur": "parametre", "ad": "son", "eski": 6.0, "yeni": 7.5}
    assert y["parametreler"] == {**m["parametreler"], "son": 7.5}


KILITLI = [
    ({"cep_derinligi": 4}, "=2*cep_derinligi"),
    ({}, "=cep_derinligi+0"),
    ({"cep_derinligi": "=kalinlik/2"}, "=cep_derinligi"),
    ({"cep_derinligi": "=ara", "ara": "=kalinlik-4"}, "=cep_derinligi"),
]


@pytest.mark.parametrize("parametreler, ifade", KILITLI)
def test_karmasik_ifade_kilitli(parametreler, ifade):
    """Tutamak görünür (değeri okunur) ama kilitlidir; sürükleme reddedilir, model aynı kalır."""
    m = do.flans(**parametreler)
    m["adimlar"][3]["mesafe"] = ifade
    once = copy.deepcopy(m)
    (t,) = tutamaklar(m, 4)
    assert isinstance(t.kilit, str) and t.kilit.strip()
    assert t.parametre is None
    beklenen = -insa(m)[1].adimlar[3].dV / (36 * 24)  # cep hacmi / alanı
    assert t.deger == pytest.approx(beklenen, rel=1e-6)
    with pytest.raises(GeometryError):
        surukle(m, "cep", "mesafe", 5.0)
    assert m == once


# --- k ve hatalar --------------------------------------------------------------------------------------


def test_bos_durumlar():
    assert tutamaklar(do.flans(), 0) == []
    assert tutamaklar(mo.model([])) == []


@pytest.mark.parametrize("k", [-1, 7])
def test_k_araligi(k):
    with pytest.raises(GeometryError):
        tutamaklar(do.flans(), k)


def test_kurulamayan_adim():
    """Hatalı son adım yalnız onu içeren k'de hata verir; önceki adımların tutamakları durur."""
    m = do.delik_ekle(do.flans(), 13.0, cesit="havsa", csk_d=12.0, csk_angle=90.0)
    assert insa(m)[1].hata is not None
    for k in (None, 8):
        with pytest.raises(GeometryError):
            tutamaklar(m, k)
    assert [t.olcu for t in tutamaklar(m, 4)] == ["mesafe"]


def test_onbellekle_ayni_ve_model_degismez():
    onb, m = Onbellek(), do.flans()
    once = copy.deepcopy(m)
    for k in (None, 4, 1, 4, 2, None):
        assert tutamaklar(m, k, onb) == tutamaklar(m, k)
    assert m == once
    m["parametreler"]["cep_derinligi"] = "5"
    assert tutamaklar(m, 4, onb)[0].deger == 5.0


# --- surukle -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ifade", [8, 8.0, "8", "=8"])
def test_surukle_duz_sayi(ifade):
    m = do.flans()
    m["adimlar"][3]["mesafe"] = ifade
    once = copy.deepcopy(m)
    y, d = surukle(m, "cep", "mesafe", 5)
    assert m == once
    assert d == {"tur": "olcu", "ad": "cep/mesafe", "eski": 8.0, "yeni": 5.0}
    assert type(d["eski"]) is float and type(d["yeni"]) is float
    beklenen = copy.deepcopy(once)
    beklenen["adimlar"][3]["mesafe"] = 5.0
    assert y == beklenen and type(y["adimlar"][3]["mesafe"]) is float


def test_surukle_parametre():
    """Karar 5: bağlı ölçüde parametre değişir, adımdaki ifade aynı kalır; aynı parametreye bağlı diğer
    adımlar da izler (kalinlik: plaka ve üst eskiz düzlemleri)."""
    m = do.flans()
    once = copy.deepcopy(m)
    y, d = surukle(m, "plaka", "mesafe", 15)
    assert m == once
    assert d == {"tur": "parametre", "ad": "kalinlik", "eski": 12.0, "yeni": 15.0}
    assert y["adimlar"] == once["adimlar"]
    assert y["parametreler"] == {**once["parametreler"], "kalinlik": 15.0}
    assert type(y["parametreler"]["kalinlik"]) is float
    p, r = insa(y)
    assert r.hata is None
    V = 100 * 70 * 15 - 36 * 24 * 8 - 4 * math.pi * 3.3**2 * 15
    assert p.volume == pytest.approx(V, rel=1e-6)


def test_surukle_eskiz_olcusu():
    m = do.flans()
    y, d = surukle(m, "plaka_eskizi", "olculer/4", 96.5)
    assert d == {"tur": "parametre", "ad": "genislik", "eski": 100.0, "yeni": 96.5}
    m["adimlar"][0]["olculer"]["4"] = 100
    y, d = surukle(m, "plaka_eskizi", "olculer/4", 96.5)
    assert d == {"tur": "olcu", "ad": "plaka_eskizi/olculer/4", "eski": 100.0, "yeni": 96.5}
    assert y["adimlar"][0]["olculer"] == {"4": 96.5, "5": "=boy"}


def test_surukleme_ucu_izler():
    """Yeni değerin tutamağı aynı taban ve yönde; ucu Δs = carpan · Δdeger kayar."""
    m = do.delik_ekle(do.flans(), 9.0, 5.0)
    for t0, yeni in zip(tutamaklar(m), (7.0, 8.0), strict=True):
        y, _ = surukle(m, t0.adim, t0.olcu, yeni)
        t1 = next(t for t in tutamaklar(y) if t.olcu == t0.olcu)
        assert t1.deger == yeni
        beklenen = np.array(t0.yon) * t0.carpan * (yeni - t0.deger)
        assert uc(t1) - uc(t0) == pytest.approx(beklenen, abs=1e-9)


@pytest.mark.parametrize(
    "adim, olcu, deger",
    [
        ("yok", "mesafe", 5.0),
        ("cep", "yok", 5.0),
        ("plaka_eskizi", "olculer/99", 5.0),
        ("cep", "mesafe", 0.0),
        ("cep", "mesafe", -1.0),
        ("cep", "mesafe", math.nan),
        ("cep", "mesafe", math.inf),
        ("delikler", "d", 0.0),
    ],
)
def test_surukle_gecersiz(adim, olcu, deger):
    m = do.flans()
    once = copy.deepcopy(m)
    with pytest.raises(GeometryError):
        surukle(m, adim, olcu, deger)
    assert m == once


# --- JSON ----------------------------------------------------------------------------------------------


def test_tutamak_json():
    (t,) = tutamaklar(do.flans(), 4)
    J = tutamak_json(t)
    assert json.loads(json.dumps(J, allow_nan=False)) == J
    assert set(J) == {"adim", "olcu", "etiket", "deger", "parametre", "kilit", "taban", "yon", "carpan"}
    assert J["taban"] == list(t.taban) and J["yon"] == list(t.yon)
    for k in ("adim", "olcu", "etiket", "deger", "parametre", "kilit", "carpan"):
        assert J[k] == getattr(t, k)
