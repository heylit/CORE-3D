"""
Takım boyu telafisi — `tezgah.kopru.IsTanimi.boy_ofsetleri` (dict[int, float] | None, varsayılan None).

Beklenen davranış SPEC 14 ve SPEC 30'dan alındı: GRBL'de takım tablosu yoktur; takım boyu farkı ΔL her takım
değişiminden sonra `G43.1 Z<ΔL>` ile verilir. Fanuc / Haas'ta telafi `G43 H` iledir, ofset sözlüğü
geçersizdir. Ofset verilmeyince program değişmez. Ofset hareket değildir: yol, süre ve satır eşlemesi
aynı kalır.

Beklenen metinler `cam.gcode.write` çıktısından ya da elle yazılmış satırlardan gelir,
`tezgah` kodundan değil.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace

import numpy as np
import pytest

from cam.gcode import FANUC, GRBL, write
from cam.gcode.dialect import HAAS
from cam.model import CamError
from tests.tezgah import ornekler as o
from tezgah.kopru import (
    IsTanimi,
    gcode_satirlari,
    hareketler,
    is_json,
    noktalar_coz,
    noktalar_ikili,
    sim_ikili,
)

OFSET = {1: 0.0, 2: 15.0}


def _telafili(ofsetler: dict[int, float] | None = None, tanim: IsTanimi | None = None) -> IsTanimi:
    return replace(tanim or o.kucuk_is(GRBL), boy_ofsetleri=OFSET if ofsetler is None else ofsetler)


def _metin(tanim: IsTanimi) -> list[str]:
    return [s["metin"] for s in gcode_satirlari(tanim)[0]]


def _g43_1(satir: str) -> bool:
    return "G43.1" in satir.split()


def _is_sifirsiz(satirlar: list[str], tanim: IsTanimi) -> list[str]:
    """Baş satırın sonundaki iş sıfırı kodu olmadan: SPEC 14, kurulumlu GRBL programının başına ` G54` ekler.
    Bu dosya kodun yazılıp yazılmamasını değil, programın geri kalanının aynı olduğunu sınar."""
    return [satirlar[0].removesuffix(f" {tanim.kurulum.wcs.code}"), *satirlar[1:]]


def _uc_islem() -> IsTanimi:
    """T1, T2, yine T1: ofset her takım değişiminde yeniden yazılmalı."""
    t = o.kucuk_is(GRBL)
    return replace(t, islemler=[*t.islemler, t.islemler[0]])


# ---------------------------------------------------------------- ofset verilmeyince


@pytest.mark.parametrize("dil", [GRBL, FANUC, HAAS], ids=lambda d: d.name)
def test_ofset_verilmeyince_cikti_yazicininkiyle_ayni(dil):
    """Varsayılan None; program `write`'ın ofsetsiz çıktısıyla satır satır aynı, G43.1 yok."""
    t = o.kucuk_is(dil)
    assert t.boy_ofsetleri is None
    satirlar = _metin(t)
    assert satirlar == write(o.ops(t), dil).splitlines()
    assert not any(map(_g43_1, satirlar))
    assert _metin(replace(t, boy_ofsetleri=None)) == satirlar


# ---------------------------------------------------------------- ofset verilince


def test_her_takim_degisiminden_sonra_g43_1():
    """T1'den sonra Z0, T2'den sonra Z15; takım satırıyla G43.1 arasında hareket satırı yok."""
    satirlar, eslesme = gcode_satirlari(_telafili())
    olay: list[tuple[str, float]] = []
    for s, ar in zip(satirlar, eslesme, strict=True):
        for k in s["metin"].split():
            if k[0] == "T":
                olay.append(("T", float(k[1:])))
        if _g43_1(s["metin"]):
            z = [float(k[1:]) for k in s["metin"].split() if k[0] == "Z"]
            assert len(z) == 1
            olay.append(("dL", z[0]))
        elif ar is not None:
            olay.append(("hareket", 0.0))
    sade = [e for i, e in enumerate(olay) if e[0] != "hareket" or olay[i - 1][0] != "hareket"]
    assert sade == [
        ("T", 1.0), ("dL", 0.0), ("hareket", 0.0),
        ("T", 2.0), ("dL", 15.0), ("hareket", 0.0),
    ]  # fmt: skip


@pytest.mark.parametrize("dL", [-7.25, 0.0, 0.125, 42.5])
def test_ofset_degeri_isaretiyle_yazilir(dL):
    satirlar = [s for s in _metin(_telafili({1: 0.0, 2: dL})) if _g43_1(s)]
    assert [float(s.split("Z")[1]) for s in satirlar] == [0.0, dL]


def test_takim_geri_gelince_ofset_yeniden_yazilir():
    """T1, T2, T1: üçüncü işlem T2'nin 15 mm'siyle değil kendi ofsetiyle koşar."""
    satirlar = [s for s in _metin(_telafili(tanim=_uc_islem())) if _g43_1(s)]
    assert [float(s.split("Z")[1]) for s in satirlar] == [0.0, 15.0, 0.0]


@pytest.mark.parametrize("yap", [o.kucuk_is, _uc_islem], ids=["iki-islem", "uc-islem"])
def test_g43_1_disinda_satirlar_ve_eslesme_ayni(yap):
    """G43.1 satırları çıkarılınca program, satır → işlem ve satır → hareket eşlemesi ofsetsiz işinkiyle aynı;
    G43.1 satırı hiçbir harekete bağlı değil, takımının işlemine bağlı."""
    sade, telafili = yap(), _telafili(tanim=yap())
    s0, h0 = gcode_satirlari(sade)
    s1, h1 = gcode_satirlari(telafili)
    ofset = [i for i, s in enumerate(s1) if _g43_1(s["metin"])]
    assert len(ofset) == len(sade.islemler)
    assert [h1[i] for i in ofset] == [None] * len(ofset)
    assert [s1[i]["islem"] for i in ofset] == list(range(len(ofset)))
    kalan = [i for i in range(len(s1)) if i not in ofset]
    assert _is_sifirsiz([s1[i]["metin"] for i in kalan], telafili) == [s["metin"] for s in s0]
    assert [s1[i]["islem"] for i in kalan] == [s["islem"] for s in s0]
    assert [h1[i] for i in kalan] == h0


def test_ofset_yolu_sureyi_ve_simulasyonu_degistirmez():
    """Program sıfırı takım ucundadır; ofset yalnız tezgâhın Z'sini kaydırır, yol aynı kalır."""
    pytest.importorskip("cam.sim")
    sade, telafili = o.kucuk_is(GRBL), _telafili()
    ha, hb = hareketler(sade), hareketler(telafili)
    ga, gb = _metin(sade), _metin(telafili)
    assert [ga[h["satir"]] for h in ha] == [gb[h["satir"]] for h in hb]  # satır numarası kayar, satır aynı
    assert [{**h, "satir": 0} for h in hb] == [{**h, "satir": 0} for h in ha]
    na, nb = noktalar_coz(noktalar_ikili(sade)), noktalar_coz(noktalar_ikili(telafili))
    assert na.keys() == nb.keys()
    for ad in na.keys() - {"satir"}:
        np.testing.assert_array_equal(nb[ad], na[ad], err_msg=ad)
    assert sim_ikili(telafili) == sim_ikili(sade)
    a, b = is_json(sade), is_json(telafili)
    assert b["sure"] == a["sure"]
    assert b["kontroller"] == a["kontroller"]
    geri = next(k for k in b["kontroller"] if k["kimlik"] == "gcode_geri_okuma")
    assert geri["durum"] == "tamam"


def test_is_json_telafili_programi_tasir():
    """Ekranın indirdiği metin `is_json` satırlarıdır: G43.1 orada da var; sözlük JSON'a yazılabilir."""
    pytest.importorskip("cam.sim")
    t = _telafili()
    j = json.loads(json.dumps(is_json(t), allow_nan=False))
    beklenen = write(o.ops(o.kucuk_is(GRBL)), GRBL, length_offsets=OFSET).splitlines()
    assert _is_sifirsiz([s["metin"] for s in j["gcode"]], t) == beklenen
    assert len(j["satir_hareket"]) == len(beklenen)


# ---------------------------------------------------------------- sessiz hata yok


@pytest.mark.parametrize("ofsetler", [{}, {1: 0.0}, {2: 15.0}], ids=["bos", "T2-yok", "T1-yok"])
def test_eksik_takim_ofseti_hata(ofsetler):
    """Programdaki bir takımın ofseti yoksa program yazılmaz; boş sözlük 'ofset yok' sayılmaz."""
    with pytest.raises(CamError):
        gcode_satirlari(_telafili(ofsetler))


@pytest.mark.parametrize("dL", [math.nan, math.inf, -math.inf, np.nan])
def test_sonlu_olmayan_ofset_hata(dL):
    with pytest.raises(CamError):
        gcode_satirlari(_telafili({1: 0.0, 2: dL}))


@pytest.mark.parametrize("dil", [FANUC, HAAS], ids=lambda d: d.name)
def test_g43_h_kullanan_dilde_ofset_hata(dil):
    """Fanuc / Haas'ta telafi `G43 H` ile tezgâhın tablosundan gelir; sözlük sessizce yok sayılmaz."""
    with pytest.raises(CamError):
        gcode_satirlari(_telafili(tanim=o.kucuk_is(dil)))
