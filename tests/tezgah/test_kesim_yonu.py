"""SPEC 26 — ekstrüzyon adımının `yon`u: "geri" kesim bölgeyi yerinde bırakır, yalnız kesme yönünü çevirir.

Beklenen (SPEC 26: P = origin + u·xdir + v·ydir, kesim −normal yönünde): "ileri" −normal, "geri" +normal
yönünde keser; bölgenin (u, v) konumu ve eskiz düzlemi ikisinde de aynıdır.

Kurulum: gövde, eskiz düzleminin kesilen yanında T = 20 mm kalın bir bloktur (u 0–60, v −40–50) ve düzleme tam
dayanır. Kesim bölgeleri v = 0'dan uzaktadır; v'de aynalanan görüntüleri de gövdenin içinde kaldığı için
aynalanmış bir kesim malzeme kaldırır ve yalnız hacimle yakalanmaz. Bu yüzden konum hep ayrıca denetlenir:
sınır kutusu, kaldırılan katıdan (önce − sonra); ağırlık merkezi, momentlerden: (V0·c0 − V1·c1) / (V0 − V1).

Beklenen sayılar kapalı formdur: yarım daire alanı π r²/2, merkezi çaptan 4r/(3π) uzakta; daire π r².
"""

from __future__ import annotations

import math

import numpy as np
import pytest

pytest.importorskip("build123d", reason='build123d kurulu değil (pip install -e ".[cad]")')

from sketch.model import Arc, Circle, Line, Plane, Point, SegArc, Sketch  # noqa: E402
from sketch.regions import area, regions  # noqa: E402
from tests.tezgah import model_ornekler as mo  # noqa: E402
from tezgah.modelleme import insa  # noqa: E402

pytestmark = pytest.mark.occt

T = 20.0  # gövde kalınlığı, mm
D = 6.0  # kör kesim derinliği, mm
GOVDE = (0.0, -40.0, 60.0, 90.0)  # u0, v0, genişlik, boy
DIKDORTGEN = (10.0, 12.0, 15.0, 18.0)  # u 10–25, v 12–30; aynası v −30…−12
KONUM = 1e-5  # mm
REL = 1e-6

K = math.sqrt(0.5)
EGIK = Plane((5.0, -7.0, 11.0), (0.0, K, K), (1.0, 0.0, 0.0))

# ad → (SPEC 26 Duzlem sözlüğü, eskizin gerçek düzlemi)
DUZLEMLER = {
    "XY": ({"tur": "XY", "ofset": 0}, Plane.XY()),
    "XZ": ({"tur": "XZ", "ofset": 0}, Plane.XZ()),
    "YZ": ({"tur": "YZ", "ofset": 0}, Plane.YZ()),
    "XY+7": ({"tur": "XY", "ofset": 7}, Plane((0, 0, 7), (0, 0, 1), (1, 0, 0))),
    "XZ-4": ({"tur": "XZ", "ofset": -4}, Plane((0, 4, 0), (0, -1, 0), (1, 0, 0))),
    "egik": ({"tur": "yuz", "adim": "x0", "yuz": 0, "plane": EGIK.to_dict()}, EGIK),
}
DUZLEM = pytest.mark.parametrize("duzlem", list(DUZLEMLER))
BITIS = pytest.mark.parametrize("bitis, t", [("mesafe", D), ("boydan_boya", T)])


# --- yardımcılar ---------------------------------------------------------------------------------------


def dunya(pl: Plane, u: float, v: float, w: float = 0.0) -> np.ndarray:
    """P = origin + u·xdir + v·(normal × xdir) + w·normal (elle; to_world kullanılmaz)."""
    return pl.origin + u * pl.xdir + v * np.cross(pl.normal, pl.xdir) + w * pl.normal


def kutu(pl: Plane, uv: tuple[float, float, float, float], w0: float, w1: float) -> np.ndarray:
    """(u0, u1, v0, v1) × [w0, w1] kutusunun köşelerinden dünya sınır kutusu (min, max)."""
    u0, u1, v0, v1 = uv
    P = np.array([dunya(pl, u, v, w) for u in (u0, u1) for v in (v0, v1) for w in (w0, w1)])
    return np.array([P.min(axis=0), P.max(axis=0)])


def kur(ad: str, eskiz: Sketch, yon: str, islem="kes", bitis="mesafe", bolgeler="hepsi", ek=()) -> dict:
    """x0: gövde; x1: denenen adım. Kesimde gövde kesilen yanda, eklemede karşı yandadır."""
    duzlem, pl = DUZLEMLER[ad]
    govde_yonu = "ileri" if (yon == "geri") else "geri"
    eskiz.plane = pl
    return mo.model(
        [
            mo.eskiz_adimi("e0", mo.dikdortgen_eskiz(*GOVDE, plane=pl), duzlem),
            mo.ekstruzyon_adimi("x0", "e0", T, yon=govde_yonu),
            mo.eskiz_adimi("e1", eskiz, duzlem),
            mo.ekstruzyon_adimi("x1", "e1", D, islem=islem, bitis=bitis, yon=yon, bolgeler=bolgeler),
            *ek,
        ]
    )


def fark(m: dict):
    """x1 adımının değiştirdiği malzeme: (hacim, ağırlık merkezi, sınır kutusu, rapor). Kesimde hacim > 0."""
    p0, r0 = insa(m, 2)
    p1, r1 = insa(m, 4)
    assert r0.hata is None and r1.hata is None, r1.hata
    dV = p0.volume - p1.volume
    merkez = (p0.volume * p0.center_of_mass - p1.volume * p1.center_of_mass) / dV
    buyuk, kucuk = (p0, p1) if dV > 0 else (p1, p0)
    parcalar = [c.bounding_box() for c in (buyuk.shape - kucuk.shape).solids()]
    lo = np.min([[b.min.X, b.min.Y, b.min.Z] for b in parcalar], axis=0)
    hi = np.max([[b.max.X, b.max.Y, b.max.Z] for b in parcalar], axis=0)
    return dV, merkez, np.array([lo, hi]), r1


def denetle(sonuc, pl: Plane, A: float, uv_merkez, uv_kutu, w0: float, w1: float) -> None:
    """Değişen malzeme = alanı A, merkezi uv_merkez olan bölgenin [w0, w1] normal aralığındaki prizması."""
    dV, merkez, bb, _ = sonuc
    assert abs(dV) == pytest.approx(A * (w1 - w0), rel=REL)
    assert merkez == pytest.approx(dunya(pl, *uv_merkez, (w0 + w1) / 2), abs=KONUM)
    assert bb == pytest.approx(kutu(pl, uv_kutu, w0, w1), abs=KONUM)


def aralik(yon: str, t: float) -> tuple[float, float]:
    """Kesilen normal aralığı: ileri −normal, geri +normal yanında."""
    return (0.0, t) if yon == "geri" else (-t, 0.0)


def yarim_daire() -> tuple[Sketch, float, tuple, tuple]:
    """Çapı v = 15'te, yayı +v'ye bakan r = 8 yarım daire, merkez (30, 15)."""
    r = 8.0
    sk = Sketch(
        points={
            "m": Point(30.0, 15.0, fixed=True),
            "a": Point(38.0, 15.0, fixed=True),
            "b": Point(22.0, 15.0),  # üçü de sabit olursa çözücü IndexError verir (ayrı konu)
        },
        entities={"yay": Arc("m", "a", "b"), "cap": Line("b", "a")},
        constraints=[],
    )
    return sk, math.pi * r**2 / 2, (30.0, 15.0 + 4 * r / (3 * math.pi)), (22.0, 38.0, 15.0, 23.0)


def adali() -> tuple[Sketch, float, tuple, tuple]:
    """30 × 26 dikdörtgen (u 10–40, v 8–34) içinde (18, 27)'de r = 4 daire ada."""
    sk = mo.dikdortgen_eskiz(10.0, 8.0, 30.0, 26.0)
    sk.points["m"] = Point(18.0, 27.0, fixed=True)
    sk.entities["ada"] = Circle("m", 4.0)
    A0, A1 = 30.0 * 26.0, math.pi * 16.0
    A = A0 - A1
    return sk, A, ((A0 * 25 - A1 * 18) / A, (A0 * 21 - A1 * 27) / A), (10.0, 40.0, 8.0, 34.0)


def bolge_sirasi(sk: Sketch, A: float) -> list[int]:
    """Alanı A olan bölgenin sırası (delikli halka; içteki daire ayrı bir bölgedir)."""
    sec = [i for i, b in enumerate(regions(sk)) if area(b) == pytest.approx(A, rel=1e-9)]
    assert len(sec) == 1
    return sec


def ornekle(dongu, n: int = 720) -> np.ndarray:
    """Döngü sınırından sıralı uv noktaları; yaylar n kirişe bölünür."""
    P = []
    for s in dongu:
        if isinstance(s, SegArc):
            a0 = math.atan2(*(s.start - s.center)[::-1])
            a1 = math.atan2(*(s.end - s.center)[::-1])
            donus = (a1 - a0) % math.tau or math.tau
            if not s.ccw:
                donus = -((a0 - a1) % math.tau or math.tau)
            a = a0 + donus * np.arange(n) / n
            P += list(s.center + s.r * np.column_stack([np.cos(a), np.sin(a)]))
        else:
            P.append(s.p0)
    return np.array(P)


def cokgen_alani(P: np.ndarray) -> float:
    """İşaretli alan (ayakkabı bağı): CCW > 0."""
    x, y = P.T
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


# --- geri kesim: dikdörtgen bölge ----------------------------------------------------------------------


def test_geri_kesim_xy_elle():
    """En yalın durum, bütün sayılar elle: z = 0–20 blok, alttan 6 mm; cep x 10–25, y 12–30, z 0–6."""
    dV, merkez, bb, _ = fark(kur("XY", mo.dikdortgen_eskiz(*DIKDORTGEN), "geri"))
    assert dV == pytest.approx(15 * 18 * 6, rel=REL)
    assert merkez == pytest.approx([17.5, 21.0, 3.0], abs=KONUM)
    assert bb == pytest.approx(np.array([[10, 12, 0], [25, 30, 6]]), abs=KONUM)


@DUZLEM
@BITIS
def test_geri_kesim_yeri(duzlem, bitis, t):
    m = kur(duzlem, mo.dikdortgen_eskiz(*DIKDORTGEN), "geri", bitis=bitis)
    denetle(fark(m), DUZLEMLER[duzlem][1], 15 * 18, (17.5, 21.0), (10, 25, 12, 30), 0.0, t)


@DUZLEM
def test_ileri_ve_geri_ayni_bolge(duzlem):
    """Gerileme ve tutarlılık: iki yönün kaldırdığı malzeme eskiz düzlemine göre birbirinin aynasıdır."""
    pl = DUZLEMLER[duzlem][1]
    sk = mo.dikdortgen_eskiz(*DIKDORTGEN)
    (_, ileri, _, _), (_, geri, _, _) = (fark(kur(duzlem, sk, yon)) for yon in ("ileri", "geri"))
    assert geri - ileri == pytest.approx(D * pl.normal, abs=KONUM)


# --- geri kesim: yaylı, delikli, çok bölgeli -----------------------------------------------------------


@DUZLEM
@BITIS
def test_geri_yarim_daire(duzlem, bitis, t):
    sk, A, merkez, uv = yarim_daire()
    denetle(fark(kur(duzlem, sk, "geri", bitis=bitis)), DUZLEMLER[duzlem][1], A, merkez, uv, 0.0, t)


@pytest.mark.parametrize("duzlem", ["XY", "YZ", "egik"])
@BITIS
def test_geri_adali_bolge(duzlem, bitis, t):
    """Ada kalır: kaldırılan hacim (780 − 16π)·t ve ağırlık merkezi ada yüzünden kayık."""
    sk, A, merkez, uv = adali()
    m = kur(duzlem, sk, "geri", bitis=bitis, bolgeler=bolge_sirasi(sk, A))
    if bitis == "boydan_boya":  # ada gövdeden kopar: iki ayrı katı da sayılır
        assert len(insa(m)[0].shape.solids()) == 2
    denetle(fark(m), DUZLEMLER[duzlem][1], A, merkez, uv, 0.0, t)


@pytest.mark.parametrize("duzlem", ["XY", "XZ", "egik"])
def test_geri_cok_bolge(duzlem):
    """İki ayrı bölge: 15 × 18 (merkez 17.5, 21) ve 10 × 6 (merkez 45, −17)."""
    sk = mo.dikdortgen_eskiz(*DIKDORTGEN)
    ikinci = mo.dikdortgen_eskiz(40.0, -20.0, 10.0, 6.0)
    sk.points |= {f"{k}2": p for k, p in ikinci.points.items()}
    sk.entities |= {f"{k}2": Line(f"{c.p0}2", f"{c.p1}2") for k, c in ikinci.entities.items()}
    for p in sk.points.values():
        p.fixed = True
    sk.constraints = []
    A1, A2 = 270.0, 60.0
    merkez = ((A1 * 17.5 + A2 * 45) / (A1 + A2), (A1 * 21 - A2 * 17) / (A1 + A2))
    pl = DUZLEMLER[duzlem][1]
    denetle(fark(kur(duzlem, sk, "geri")), pl, A1 + A2, merkez, (10, 50, -20, 30), 0.0, D)
    # Yalnız küçük bölge seçilirse yalnız o kesilir
    tek = kur(duzlem, sk, "geri", bolgeler=bolge_sirasi(sk, A2))
    denetle(fark(tek), pl, A2, (45.0, -17.0), (40, 50, -20, -14), 0.0, D)


# --- eskiz düzlemi değişmez ----------------------------------------------------------------------------


@pytest.mark.parametrize("duzlem", ["XY", "XZ", "egik"])
def test_ayni_eskiz_sonraki_adimda_yerinde(duzlem):
    """Geri kesilen cep, aynı eskizden +normal yönünde eklenince tam dolar: eskiz bozulmamıştır."""
    dolgu = mo.ekstruzyon_adimi("x2", "e1", D, islem="ekle", yon="ileri")
    m = kur(duzlem, mo.dikdortgen_eskiz(*DIKDORTGEN), "geri", ek=[dolgu])
    p0, _ = insa(m, 2)
    p, r = insa(m)
    assert r.hata is None, r.hata
    assert p.volume == pytest.approx(p0.volume, rel=REL)
    assert p.center_of_mass == pytest.approx(p0.center_of_mass, abs=KONUM)


# --- Rapor.kesimler ------------------------------------------------------------------------------------


@DUZLEM
@pytest.mark.parametrize("yon", ["ileri", "geri"])
@pytest.mark.parametrize("bitis", ["mesafe", "boydan_boya"])
def test_kesim_kaydi(duzlem, yon, bitis):
    """Kayıttaki düzlem ve bölge birlikte dünyada eskizdeki yeri gösterir; kesim −plane.normal yönünde."""
    pl = DUZLEMLER[duzlem][1]
    *_, r = fark(kur(duzlem, mo.dikdortgen_eskiz(*DIKDORTGEN), yon, bitis=bitis))
    (k,) = r.kesimler
    assert k.kimlik == "x1"
    assert k.derinlik is None if bitis == "boydan_boya" else k.derinlik == pytest.approx(D)
    kesme_yonu = pl.normal if yon == "geri" else -pl.normal
    assert -k.plane.normal == pytest.approx(kesme_yonu, abs=1e-12)
    (b,) = k.bolgeler
    assert b.holes == ()
    P = ornekle(b.outer)
    assert len(P) == 4
    gercek = sorted(np.round([k.plane.to_world(p) for p in P], 6).tolist())
    beklenen = [dunya(pl, u, v) for u in (10, 25) for v in (12, 30)]
    assert np.array(gercek) == pytest.approx(np.array(sorted(np.round(beklenen, 6).tolist())), abs=KONUM)
    assert cokgen_alani(P) == pytest.approx(15 * 18, rel=1e-9)  # CCW: artı


@pytest.mark.parametrize("duzlem", ["XY", "XZ", "egik"])
@pytest.mark.parametrize("yon", ["ileri", "geri"])
def test_kesim_kaydi_yay_ve_delik(duzlem, yon):
    """Yaylar doğru yana bombeli ve döngüler sürekli; dış döngü CCW, delik CW (SketchRegion)."""
    pl = DUZLEMLER[duzlem][1]

    def dunyada(kesim, dongu) -> np.ndarray:
        for s, n in zip(dongu, (*dongu[1:], dongu[0]), strict=True):
            son = s.end if isinstance(s, SegArc) else s.p1
            bas = n.start if isinstance(n, SegArc) else n.p0
            assert son == pytest.approx(bas, abs=1e-9)
        return np.array([kesim.plane.to_world(p) for p in ornekle(dongu)])

    def eskizde(P: np.ndarray) -> np.ndarray:
        """Dünya noktalarının eskiz düzlemindeki (u, v)'si; hepsi düzlemin üstünde olmalı."""
        d = P - pl.origin
        assert np.abs(d @ pl.normal).max() < 1e-9
        return np.column_stack([d @ pl.xdir, d @ np.cross(pl.normal, pl.xdir)])

    sk, A, _, _ = yarim_daire()
    (k,) = fark(kur(duzlem, sk, yon))[3].kesimler
    (b,) = k.bolgeler
    uv = eskizde(dunyada(k, b.outer))
    assert uv[:, 1].min() == pytest.approx(15.0, abs=1e-6)
    assert uv[:, 1].max() == pytest.approx(23.0, abs=1e-3)  # örnekleme tepeyi 1e-4 içinde yakalar
    assert (uv[:, 0].min(), uv[:, 0].max()) == pytest.approx((22.0, 38.0), abs=1e-3)
    assert cokgen_alani(ornekle(b.outer)) == pytest.approx(A, rel=1e-4)

    sk, A, _, _ = adali()
    (k,) = fark(kur(duzlem, sk, yon, bolgeler=bolge_sirasi(sk, A)))[3].kesimler
    (b,) = k.bolgeler
    (delik,) = b.holes
    assert cokgen_alani(ornekle(b.outer)) == pytest.approx(30 * 26, rel=1e-9)
    assert cokgen_alani(ornekle(delik)) == pytest.approx(-16 * math.pi, rel=1e-4)
    assert eskizde(dunyada(k, delik)).mean(axis=0) == pytest.approx([18.0, 27.0], abs=1e-6)


# --- gerileme: bugün doğru olan yönler -----------------------------------------------------------------


@DUZLEM
@BITIS
def test_ileri_kesim(duzlem, bitis, t):
    sk, A, merkez, uv = yarim_daire()
    denetle(
        fark(kur(duzlem, sk, "ileri", bitis=bitis)), DUZLEMLER[duzlem][1], A, merkez, uv, *aralik("ileri", t)
    )


@DUZLEM
@pytest.mark.parametrize("yon", ["ileri", "geri"])
def test_ekle_yonleri(duzlem, yon):
    """ekle: ileri +normal, geri −normal yönünde; gövde karşı yanda, bölge yerinde."""
    sk, A, merkez, uv = yarim_daire()
    w = (0.0, D) if yon == "ileri" else (-D, 0.0)
    sonuc = fark(kur(duzlem, sk, yon, islem="ekle"))
    assert sonuc[0] < 0
    denetle(sonuc, DUZLEMLER[duzlem][1], A, merkez, uv, *w)
