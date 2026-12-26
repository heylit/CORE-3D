"""SPEC 62 K6 ve K8 (artımlı kısım) — önbellekli kurulum ve plan, önbelleksiz tam hesapla birebir aynı.

Yalnız SPEC 62 (Teori §4, K6, K8) ve `tezgah/artimli.py` iskeletinin açıklamalarından yazıldı; gövde
okunmadı. Başvuru her yerde önbelleksiz `modelleme.insa` + `cam.plan.plan_mill`; karşılaştırma toleranssız.
"""

from __future__ import annotations

import copy
import math
import os
import time

import numpy as np
import pytest

pytest.importorskip("build123d", reason='build123d kurulu değil (pip install -e ".[cad]")')

from cam.model import CamError, Stock  # noqa: E402
from cam.plan import MillOptions, plan_mill  # noqa: E402
from geometry.part import GeometryError  # noqa: E402
from tests.tezgah import deneyim_ornekleri as do  # noqa: E402
from tests.tezgah import model_ornekler as mo  # noqa: E402
from tezgah.artimli import Onbellek, olcu_degistir  # noqa: E402
from tezgah.fark import islem_sureleri, plan_farki  # noqa: E402
from tezgah.model_kopru import ag_ikili, rapor_json  # noqa: E402
from tezgah.modelleme import insa  # noqa: E402

pytestmark = pytest.mark.occt

STOK = Stock(-1.0, -1.0, 0.0, 101.0, 71.0, 13.0)  # flanş kutusu (100 × 70 × 12) + 1 mm


def kati_ayni(sonuc, model: dict) -> None:
    """(parça, rapor) = önbelleksiz insa(model): hacim, kutu, ağ baytları ve rapor bit düzeyinde."""
    p, r = sonuc
    p0, r0 = insa(model)
    assert rapor_json(r) == rapor_json(r0)
    assert [k.kimlik for k in r.kesimler] == [k.kimlik for k in r0.kesimler]
    assert (p is None) == (p0 is None)
    if p is not None:
        assert p.volume == p0.volume
        assert np.array_equal(np.array(p.bbox), np.array(p0.bbox))
        assert ag_ikili(p) == ag_ikili(p0)


def plan_ayni(a, b) -> None:
    """Plan özeti, hareketler, planlanamayanlar, notlar ve süreler toleranssız aynı."""
    assert a.summary() == b.summary()
    assert a.unplanned == b.unplanned
    assert a.notes == b.notes
    for x, y in zip(a.ops, b.ops, strict=True):
        tx, ty = do.yol(x), do.yol(y)
        assert tx.start == ty.start
        assert tx.moves == ty.moves
        assert tx.rpm == ty.rpm
    assert islem_sureleri(a) == islem_sureleri(b)


def tam_ayni(onb: Onbellek, model: dict, lib, stok=None, **kw) -> None:
    p0, r0 = insa(model)
    assert r0.hata is None, r0.hata
    s = do.stok(p0) if stok is None else stok
    p, plan, r = onb.insa_ve_planla(model, s, lib, do.MALZEME, **kw)
    assert p.volume == p0.volume
    assert rapor_json(r) == rapor_json(r0)
    plan_ayni(plan, plan_mill(p0, s, lib, do.MALZEME, **kw))


# --- katı önbelleği ------------------------------------------------------------------------------------


def test_insa_onbelleksizle_ayni_ve_sayaclar():
    """6 adımlı flanş: ilk kurulum 6 kaçırma; aynısı 6 isabet; yalnız son adım değişince 5 isabet + 1."""
    onb, m = Onbellek(), do.flans()
    sifir = {"adim_isabet": 0, "adim_kacirma": 0, "plan_isabet": 0, "plan_kacirma": 0}
    assert onb.istatistik() == sifir
    kati_ayni(onb.insa(m), m)
    assert onb.istatistik() == {**sifir, "adim_kacirma": 6}
    kati_ayni(onb.insa(copy.deepcopy(m)), m)
    assert onb.istatistik() == {**sifir, "adim_isabet": 6, "adim_kacirma": 6}
    m2 = olcu_degistir(m, "delikler", "d", 7.0)
    kati_ayni(onb.insa(m2), m2)
    assert onb.istatistik() == {**sifir, "adim_isabet": 11, "adim_kacirma": 7}


def test_parametre_degisimi_eski_katiyi_vermez():
    onb = Onbellek()
    for m in (do.flans(), do.flans(cep_derinligi=5), do.flans(kalinlik=15), do.flans(genislik=110)):
        kati_ayni(onb.insa(m), m)


def test_on_ek_ve_uzanti_birbirini_bozmaz():
    """Kısa model uzun modelden sonra kurulunca raporda yalnız kendi adımları olur; önce dönen sonuç da
    sonradan kurulan uzantıyla değişmez (ön ek durumları paylaşılan Rapor / eskiz taşımamalı)."""
    onb, m = Onbellek(), do.flans()
    on_ek = {**m, "adimlar": m["adimlar"][:4]}
    ilk = onb.insa(on_ek)
    kati_ayni(ilk, on_ek)
    kati_ayni(onb.insa(m), m)
    kati_ayni(ilk, on_ek)
    kati_ayni(onb.insa(on_ek), on_ek)
    dal = do.delik_ekle(on_ek, 9.0, 5.0)  # aynı ön ekten başka dal
    kati_ayni(onb.insa(dal), dal)
    kati_ayni(onb.insa(m), m)


def test_donen_raporu_degistirmek_onbellegi_bozmaz():
    onb, m = Onbellek(), do.flans()
    _, r = onb.insa(m)
    r.adimlar.clear()
    r.kontroller.clear()
    r.kesimler.clear()
    kati_ayni(onb.insa(m), m)


def test_girdi_modeli_degismez_ve_kopyalanir():
    """Çağıran modeli sonradan yerinde değiştirirse önbellek eski sonucu vermez."""
    onb, m = Onbellek(), do.flans()
    once = copy.deepcopy(m)
    onb.insa(m)
    assert m == once
    m["adimlar"][-1]["d"] = 8.0
    kati_ayni(onb.insa(m), m)


def test_basarisiz_adim_onbellege_girmez():
    """Havşa çapı delikten küçük → son adım hata. Rapor önbelleksizle aynı; tekrarında da hata sürer,
    düzeltilince kurulur."""
    onb = Onbellek()
    iyi = do.delik_ekle(do.flans(), 6.6, cesit="havsa", csk_d=12.0, csk_angle=90.0)
    kotu = olcu_degistir(iyi, "komut_1", "d", 13.0)
    assert insa(kotu)[1].hata is not None
    for _ in range(2):
        kati_ayni(onb.insa(kotu), kotu)
    kati_ayni(onb.insa(iyi), iyi)
    kati_ayni(onb.insa(kotu), kotu)


def test_kati_yoksa():
    """Yalnız eskiz: parça None, rapor aynı; plan istenirse GeometryError."""
    onb, m = Onbellek(), do.flans()
    m["adimlar"] = m["adimlar"][:1]
    kati_ayni(onb.insa(m), m)
    with pytest.raises(GeometryError):
        onb.insa_ve_planla(m, STOK, do.kutuphane(), do.MALZEME)


def test_kurulamayan_model_planlanmaz():
    m = do.delik_ekle(do.flans(), 13.0, cesit="havsa", csk_d=12.0, csk_angle=90.0)
    onb = Onbellek()
    for _ in range(2):
        with pytest.raises(GeometryError):
            onb.insa_ve_planla(m, STOK, do.kutuphane(), do.MALZEME)


@pytest.mark.parametrize("boyut", [1, 2])
def test_kucuk_onbellek_dogru(boyut):
    """LRU sınırı yalnız hızı etkiler, sonucu değil."""
    onb, lib = Onbellek(boyut=boyut), do.kutuphane()
    for m in (do.flans(), do.flans(cep_derinligi=5), do.flans()):
        tam_ayni(onb, m, lib)


def test_temizle():
    onb, m = Onbellek(), do.flans()
    onb.insa_ve_planla(m, STOK, do.kutuphane(), do.MALZEME)
    onb.temizle()
    assert set(onb.istatistik().values()) == {0}
    kati_ayni(onb.insa(m), m)
    assert onb.istatistik()["adim_isabet"] == 0 and onb.istatistik()["adim_kacirma"] == 6


# --- plan önbelleği ------------------------------------------------------------------------------------


def test_plan_sayaclari():
    """Aynı model: plan isabeti. Özellikleri değiştirmeyen adım (kullanılmayan eskiz): yine isabet."""
    onb, lib, m = Onbellek(), do.kutuphane(), do.flans()
    tam_ayni(onb, m, lib)
    s = onb.istatistik()
    assert (s["plan_isabet"], s["plan_kacirma"]) == (0, 1)
    tam_ayni(onb, m, lib)
    s = onb.istatistik()
    assert (s["plan_isabet"], s["plan_kacirma"]) == (1, 1)
    m["adimlar"].append(
        mo.eskiz_adimi("bos", mo.dikdortgen_eskiz(0.0, 0.0, 5.0, 5.0), {"tur": "XY", "ofset": 0})
    )
    tam_ayni(onb, m, lib)
    s = onb.istatistik()
    assert (s["plan_isabet"], s["plan_kacirma"]) == (2, 1)


def test_plan_anahtari_her_girdiyi_kapsar():
    """Stok, seçenek, kütüphane (yerinde değişiklik dahil) değişince eski plan dönmez."""
    onb, m = Onbellek(), do.flans()
    lib = do.kutuphane()
    tam_ayni(onb, m, lib)
    tam_ayni(onb, m, lib, stok=Stock(-1.0, -1.0, 0.0, 101.0, 71.0, 12.5))
    tam_ayni(onb, m, lib, options=MillOptions(n_max=3000.0))
    tam_ayni(onb, m, do.ornek_kutuphane())
    lib.get(20).cutting[do.MALZEME].Vc = 40.0
    tam_ayni(onb, m, lib)
    assert onb.istatistik()["plan_isabet"] == 0


def test_plan_malzemeye_bagli():
    """C45 ve AlMg3 aynı özelliklerde farklı devir verir (Vc 150 / 400)."""
    onb, m, lib = Onbellek(), do.flans(), do.kutuphane()
    p0, _ = insa(m)
    for malzeme in ("AlMg3", "C45", "AlMg3"):
        plan = onb.insa_ve_planla(m, STOK, lib, malzeme)[1]
        assert plan.material == malzeme
        plan_ayni(plan, plan_mill(p0, STOK, lib, malzeme))


def test_plan_hatasi_gecer():
    """plan_mill CamError verirse (parça stok altında) aynı hata çıkar; sonra doğru stokla plan kurulur."""
    onb, lib, m = Onbellek(), do.kutuphane(), do.flans()
    with pytest.raises(CamError):
        onb.insa_ve_planla(m, Stock(-1.0, -1.0, 5.0, 101.0, 71.0, 13.0), lib, do.MALZEME)
    tam_ayni(onb, m, lib)


# --- K6: rastgele ölçü değişiklikleri ------------------------------------------------------------------

# (adım, ölçü ya da parametre, alt, üst): sınırlar cep, delikler ve plaka birbirine değmeyecek seçildi.
DEGISIKLIKLER = [
    (None, "genislik", 96.0, 110.0),
    (None, "boy", 66.0, 80.0),
    (None, "kalinlik", 11.0, 16.0),
    (None, "cep_derinligi", 2.0, 10.0),
    ("cep", "mesafe", 2.0, 10.0),
    ("delikler", "d", 4.0, 8.0),
    ("komut_1", "derinlik", 2.0, 10.0),
    ("komut_1", "d", 3.0, 9.0),
]


def _dizi(n: int, tohum: int) -> None:
    rng = np.random.default_rng(tohum)
    lib, onb = do.kutuphane(), Onbellek()
    m = do.delik_ekle(do.flans(), 6.0, 6.0)
    tam_ayni(onb, m, lib)
    for _ in range(n):
        adim, ad, alt, ust = DEGISIKLIKLER[int(rng.integers(len(DEGISIKLIKLER)))]
        v = float(round(rng.uniform(alt, ust) * 2) / 2)  # 0.5 mm adım: aynı değere dönüşler de olur
        if adim is None:
            m = copy.deepcopy(m)
            m["parametreler"][ad] = v
        else:
            m = olcu_degistir(m, adim, ad, v)
        tam_ayni(onb, m, lib)
    # Son ölçüyü değiştiren adımda önceki 7 adımın katısı önbellekten gelir.
    once = onb.istatistik()
    m = olcu_degistir(m, "komut_1", "d", 7.25)
    tam_ayni(onb, m, lib)
    sonra = onb.istatistik()
    assert sonra["adim_isabet"] - once["adim_isabet"] == 7
    assert sonra["adim_kacirma"] - once["adim_kacirma"] == 1


def test_k6_kisa_dizi():
    _dizi(4, tohum=1)


@pytest.mark.slow
def test_k6_elli_degisiklik():
    _dizi(50, tohum=62)


# --- K8: gecikme bütçesi -------------------------------------------------------------------------------


@pytest.mark.slow
def test_k8_artimli_gecikme():
    """Flanşta tek ölçü değişikliği (model + plan + süre farkı) ≤ 300 ms; CI'da yalnız yazılır."""
    lib, onb = do.kutuphane(), Onbellek()
    m = do.flans()
    _, plan, _ = onb.insa_ve_planla(m, STOK, lib, do.MALZEME)
    t_eski = islem_sureleri(plan)
    sureler = []
    for d in np.arange(3.0, 8.0, 0.5):
        yeni = olcu_degistir(m, "cep", "mesafe", float(d))
        t0 = time.perf_counter()
        _, p2, _ = onb.insa_ve_planla(yeni, STOK, lib, do.MALZEME)
        plan_farki(plan, p2, t_eski, islem_sureleri(p2))
        sureler.append(time.perf_counter() - t0)
    en_kotu = max(sureler)
    print(f"SPEC 62 K8: artımlı yeniden hesap en kötü {en_kotu * 1e3:.0f} ms ({len(sureler)} değişiklik)")
    if not os.environ.get("CI"):
        assert en_kotu <= 0.300


# --- olcu_degistir -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "adim, olcu, deger",
    [("cep", "mesafe", 5.0), ("delikler", "d", 7.5), ("cep", "mesafe", "=kalinlik/2")],
)
def test_olcu_degistir_adim_olcusu(adim, olcu, deger):
    m = do.flans()
    once = copy.deepcopy(m)
    y = olcu_degistir(m, adim, olcu, deger)
    assert m == once
    beklenen = copy.deepcopy(once)
    beklenen["adimlar"][do.ADIMLAR.index(adim)][olcu] = deger
    assert y == beklenen


def test_olcu_degistir_eskiz_olcusu_ve_derin_kopya():
    m = do.flans()
    once = copy.deepcopy(m)
    y = olcu_degistir(m, "plaka_eskizi", "olculer/4", 90.0)
    beklenen = copy.deepcopy(once)
    beklenen["adimlar"][0]["olculer"]["4"] = 90.0
    assert y == beklenen
    y["parametreler"]["boy"] = "1"
    y["adimlar"][0]["eskiz"]["points"]["a"]["x"] = 9.0
    assert m == once
    # Kurulumda etkili: plaka 90 × 70 × 12
    assert insa(olcu_degistir(m, "plaka_eskizi", "olculer/4", 90.0), 2)[0].volume == pytest.approx(
        90 * 70 * 12, rel=1e-9
    )


@pytest.mark.parametrize(
    "adim, olcu, deger",
    [
        ("yok", "mesafe", 5.0),
        ("cep", "yok", 5.0),
        ("cep", "d", 5.0),
        ("cep", "olculer/4", 5.0),
        ("plaka_eskizi", "olculer/99", 5.0),
        ("plaka_eskizi", "olculer/x", 5.0),
        ("plaka_eskizi", "olculer/", 5.0),
        ("cep", "mesafe", math.nan),
        ("cep", "mesafe", math.inf),
        ("cep", "mesafe", True),
        ("cep", "mesafe", ""),
        ("cep", "mesafe", "   "),
    ],
)
def test_olcu_degistir_gecersiz(adim, olcu, deger):
    m = do.flans()
    once = copy.deepcopy(m)
    with pytest.raises(GeometryError):
        olcu_degistir(m, adim, olcu, deger)
    assert m == once
