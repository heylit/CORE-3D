"""SPEC AT4 testleri: Sinumerik delik çevrimleri (MCALL CYCLE81 / 82 / 83 / 84).

Testler yalnız SPEC AT4 metninden, `cam.post.post` / `read_sinumerik` imzalarından ve Siemens kaynağından
yazıldı; `cam/post/` uygulama gövdeleri okunmadı.

Parametre sırası ve anlamı (Siemens, "SINUMERIK 840D G-code / Cycles programming", CYCLE81–84 tabloları):
- CYCLE81(RTP, RFP, SDIS, DP, DPR, ...)
- CYCLE82(RTP, RFP, SDIS, DP, DPR, DTB, ...)                    DTB: dipte bekleme [s]
- CYCLE83(RTP, RFP, SDIS, DP, DPR, FDEP, FDPR, DAM, DTB, DTS, FRF, VARI, ...)
  VARI = 0 talaş kırma, VARI = 1 talaş boşaltma (tam geri çekme); FDEP ilk delme derinliği (mutlak),
  DAM sonraki dalma miktarı.
- CYCLE84(RTP, RFP, SDIS, DP, DPR, DTB, SDAC, MPIT, PIT, POSS, SST, SST1, ...)
  SDAC: çevrim sonrası dönüş yönü (3/4/5 = M3/M4/M5), MPIT: metrik diş büyüklüğü, PIT: hatve,
  SST: kılavuz devri.
- RTP, RFP, DP mutlak; DPR artımlı; SDIS işaretsiz, RFP'ye eklenir (R = RFP + SDIS).
Eşleme (SPEC AT4 Kapsam 2): RTP = G98 → güvenli Z / G99 → R, RFP = malzeme üstü, SDIS = R − RFP,
DP = mutlak dip Z, DPR boş; CYCLE83'te FDEP = RFP − Q, DAM = Q, VARI = 1.

Kodlanmamış kriterler `xfail(strict=True)`: kod commit'i gelince geçerler, işaret test oturumunda kalkar.
Yeşil korumalar (işaretsiz) bugünkü `cycles` yokken davranışı sabitler.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import replace
from pathlib import Path

import pytest

from cam.model import CamError, MoveType, Tool, Toolpath
from cam.post import post, read_sinumerik
from tests.cam.cevrimler_ortak import ornek_a, ornek_b
from tests.cam.post31_ortak import DELIKLER, KURULUM, drill, ornek
from tests.cam.post_ortak import takim, tutucu

SIN_M = "ORNEK-SINUMERIK-DIK"
SAFE_Z = 5.0
RFP = 0.0  # malzeme üstü (stock_top); KURULUM ham malzemesinin üstü de 0
TOL = 0.5e-3 + 1e-9  # SPEC 31 toleransı (3 ondalık)
ALTIN = Path(__file__).parent / "data" / "at4_k1_altin.json"

uygulanmadi = pytest.mark.xfail(strict=True, reason="SPEC AT4: Sinumerik çevrimleri henüz kodlanmadı")


# ---------------------------------------------------------------- yardımcılar


def makine():
    return ornek(SIN_M)


def boylu(op):
    """SPEC 04b örnek op'unun takımına ölçü boyu ver (Z kursu olan profilde boy zorunlu)."""
    op.tool = replace(op.tool, stickout=40.0, holder=tutucu(60.0))
    return op


def g82():
    return boylu(ornek_a())  # punta, dwell 0,5 s, z = −3, r = 2, delikler (10,10), (30,10)


def g84():
    return boylu(ornek_b())  # M8 × 1,25, rpm 500, z = −15,75, r = 2, delik (10,10)


def dort_delik(kind: str = "G81", retract: str = "G98"):
    op = drill(kind, retract)
    op.holes = [(10.0, 10.0), (30.0, 10.0), (30.0, 25.0), (10.0, 25.0)]
    return op


def g83_k3():
    """K3: derinlik 20 (RFP 0 → dip −20), Q = 6."""
    op = drill("G83", "G98")
    op.z = -20.0
    op.q = 6.0
    return op


def yaz(ops, cycles: bool | None = None) -> str:
    kw = {} if cycles is None else {"cycles": cycles}
    return post(ops, makine(), KURULUM, safe_z=SAFE_Z, stock_top=RFP, **kw)


def takimlar(ops) -> dict[int, Tool]:
    return {op.tool.id: op.tool for op in ops}


def oku(text: str, ops) -> list[Toolpath]:
    return read_sinumerik(text, takimlar(ops))


def cagrilar(text: str, ad: str) -> list[list[str]]:
    """`ad(...)` çağrılarının parametreleri (boşluksuz metin; boş parametre '')."""
    return [[a.strip() for a in m.group(1).split(",")] for m in re.finditer(rf"\b{ad}\(([^)]*)\)", text)]


def tek_cagri(text: str, ad: str) -> list[str]:
    c = cagrilar(text, ad)
    assert len(c) == 1, f"{ad} çağrısı {len(c)} kez: {text}"
    return c[0]


def sayi(s: str) -> float:
    return float(s)


def satirlar(text: str) -> list[str]:
    return [s.strip() for s in text.splitlines()]


def kelime(satir: str, harf: str) -> float | None:
    m = re.search(rf"\b{harf}([+-]?(?:\d+\.?\d*|\.\d+))", satir)
    return None if m is None else float(m.group(1))


def gezinti(tps: list[Toolpath]):
    """(önceki nokta, hareket) çiftleri, bütün yollar boyunca."""
    for tp in tps:
        p = tp.start
        for mv in tp.moves:
            yield p, mv
            p = mv.end


def dipler(tps: list[Toolpath]) -> dict[tuple[float, float], float]:
    """Her delik konumu (x, y) → kesme (G1) hareketlerinin en düşük Z'si."""
    d: dict[tuple[float, float], float] = {}
    for _, mv in gezinti(tps):
        if mv.type is MoveType.LINEAR:
            k = (round(mv.end[0], 3), round(mv.end[1], 3))
            d[k] = min(d.get(k, math.inf), mv.end[2])
    return d


def dalmalar(tps: list[Toolpath], xy: tuple[float, float]) -> list[float]:
    """`xy` deliğinde aşağı doğru G1 hareketlerinin bitiş Z'leri (sırayla)."""
    z = []
    for p, mv in gezinti(tps):
        if (
            mv.type is MoveType.LINEAR
            and abs(mv.end[0] - xy[0]) < TOL
            and abs(mv.end[1] - xy[1]) < TOL
            and mv.end[2] < p[2] - 1e-9
        ):
            z.append(mv.end[2])
    return z


def ayni_dipler(a: dict, b: dict) -> None:
    assert a.keys() == b.keys()
    for k in a:
        assert a[k] == pytest.approx(b[k], abs=TOL), k


# ---------------------------------------------------------------- yeşil korumalar (bugünkü davranış)


@pytest.mark.parametrize("kind,retract", DELIKLER)
def test_koruma_cevrimsiz_cikti_altinla_ayni(kind, retract):
    """`cycles` verilmeden çıktı AT4 öncesi main'in çıktısıyla bayt bayt aynı (K1'in bugünkü yarısı)."""
    altin = json.loads(ALTIN.read_text(encoding="utf-8"))
    assert yaz([drill(kind, retract)]) == altin[f"{kind}-{retract}"]


def test_koruma_cevrimsiz_mcall_yok():
    assert "MCALL" not in yaz([dort_delik()])
    assert "CYCLE8" not in yaz([dort_delik()])


@pytest.mark.parametrize("op", [g82, g84], ids=["G82", "G84"])
def test_koruma_cevrimsiz_g82_g84_reddedilir(op):
    """Çevrimsiz Sinumerik G82 / G84 yazamaz (SPEC 31): CamError, metin yok."""
    with pytest.raises(CamError):
        yaz([op()])


# ---------------------------------------------------------------- K1 cycles=False


@uygulanmadi
@pytest.mark.parametrize("kind,retract", DELIKLER)
def test_K1_cycles_false_bayt_bayt_ayni(kind, retract):
    altin = json.loads(ALTIN.read_text(encoding="utf-8"))
    assert yaz([drill(kind, retract)], cycles=False) == altin[f"{kind}-{retract}"]


@uygulanmadi
def test_K1_cycles_varsayilan_false():
    assert yaz([dort_delik()], cycles=False) == yaz([dort_delik()])


@uygulanmadi
def test_K1_cycles_sinumerik_disinda_cikti_degismez():
    """cycles yalnız Sinumerik'te anlamlı; ISO profilde True/False aynı çıktı ya da açık CamError."""
    m = replace(makine(), controller="fanuc")
    a = post([dort_delik()], m, KURULUM, safe_z=SAFE_Z, stock_top=RFP, cycles=False)
    try:
        b = post([dort_delik()], m, KURULUM, safe_z=SAFE_Z, stock_top=RFP, cycles=True)
    except CamError:
        return
    assert a == b


# ---------------------------------------------------------------- K2 MCALL CYCLE81 yapısı


@uygulanmadi
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K2_g81_tek_mcall_dort_konum_bir_kapanis(retract):
    op = dort_delik("G81", retract)
    s = satirlar(yaz([op], cycles=True))
    acilis = [i for i, x in enumerate(s) if x.startswith("MCALL CYCLE81(")]
    kapanis = [i for i, x in enumerate(s) if x == "MCALL"]
    assert len(acilis) == 1 and len(kapanis) == 1, s
    i, j = acilis[0], kapanis[0]
    assert i < j
    konumlar = [x for x in s[i + 1 : j] if x and not x.startswith(";")]
    assert len(konumlar) == 4, konumlar
    # Konum satırları modal: eksik X / Y bir önceki değeri korur.
    x = y = None
    gercek = []
    for satir in konumlar:
        assert "CYCLE" not in satir and kelime(satir, "Z") is None, satir
        x = kelime(satir, "X") if kelime(satir, "X") is not None else x
        y = kelime(satir, "Y") if kelime(satir, "Y") is not None else y
        gercek.append((x, y))
    # İlk deliğin konumu MCALL'dan önce verilmişse çevrim orada çalışmaz: dört konum da çağrının içinde.
    assert gercek == [pytest.approx(h, abs=TOL) for h in op.holes]


@uygulanmadi
def test_K2_g81_g1_z_delme_satiri_yok():
    text = yaz([dort_delik()], cycles=True)
    for satir in satirlar(text):
        assert not (re.search(r"\bG1\b", satir) and kelime(satir, "Z") is not None), satir
    # Modal G1 sonrası yalnız Z satırı da olmamalı: çevrimli programda hiç G1 yok.
    assert not any(re.search(r"\bG1\b", x) for x in satirlar(text))


@uygulanmadi
@pytest.mark.parametrize("retract,rtp", [("G98", SAFE_Z), ("G99", 1.0)])
def test_K2_cycle81_parametreleri(retract, rtp):
    """RTP (G98 → güvenli Z, G99 → R), RFP = malzeme üstü, SDIS = R − RFP, DP mutlak dip, DPR boş."""
    op = dort_delik("G81", retract)
    a = tek_cagri(yaz([op], cycles=True), "CYCLE81")
    assert len(a) >= 5
    assert sayi(a[0]) == pytest.approx(rtp, abs=TOL)
    assert sayi(a[1]) == pytest.approx(RFP, abs=TOL)
    assert sayi(a[2]) == pytest.approx(op.r - RFP, abs=TOL)
    assert sayi(a[2]) >= 0  # SDIS işaretsiz (Siemens)
    assert sayi(a[3]) == pytest.approx(op.z, abs=TOL)
    assert a[4] == ""


@uygulanmadi
@pytest.mark.parametrize(
    "ops,ad", [([dort_delik("G83")], "CYCLE83"), ([g82()], "CYCLE82"), ([g84()], "CYCLE84")]
)
def test_K2_diger_cevrimler_tek_mcall(ops, ad):
    s = satirlar(yaz(ops, cycles=True))
    assert sum(x.startswith(f"MCALL {ad}(") for x in s) == 1, s
    assert s.count("MCALL") == 1, s


@uygulanmadi
def test_K2_iki_delik_op_iki_cagri_iki_kapanis():
    """Her op kendi MCALL'ını açar ve kapatır; modal çağrı sonraki op'a taşmaz."""
    a = dort_delik("G81")
    b = replace(dort_delik("G83"), name="gaga", tool=takim(2, L=100.0))
    s = satirlar(yaz([a, b], cycles=True))
    acilis = [i for i, x in enumerate(s) if x.startswith("MCALL CYCLE")]
    kapanis = [i for i, x in enumerate(s) if x == "MCALL"]
    assert len(acilis) == 2 and len(kapanis) == 2
    assert acilis[0] < kapanis[0] < acilis[1] < kapanis[1]
    takim_degisimi = next(i for i, x in enumerate(s) if re.match(r"T2\b", x))
    assert kapanis[0] < takim_degisimi < acilis[1]


# ---------------------------------------------------------------- CYCLE83 / 82 / 84 parametreleri


@uygulanmadi
@pytest.mark.parametrize("retract,rtp", [("G98", SAFE_Z), ("G99", 1.0)])
def test_cycle83_parametreleri(retract, rtp):
    """FDEP = RFP − Q (mutlak), DAM = Q, VARI = 1 (talaş boşaltma); DPR ve FDPR boş."""
    op = dort_delik("G83", retract)
    a = tek_cagri(yaz([op], cycles=True), "CYCLE83")
    assert len(a) >= 12
    assert sayi(a[0]) == pytest.approx(rtp, abs=TOL)
    assert sayi(a[1]) == pytest.approx(RFP, abs=TOL)
    assert sayi(a[2]) == pytest.approx(op.r - RFP, abs=TOL)
    assert sayi(a[3]) == pytest.approx(op.z, abs=TOL)
    assert a[4] == ""
    assert sayi(a[5]) == pytest.approx(RFP - op.q, abs=TOL)
    assert a[6] == ""
    assert sayi(a[7]) == pytest.approx(op.q, abs=TOL)
    assert sayi(a[11]) == 1


@uygulanmadi
def test_cycle82_dtb_saniye():
    op = g82()
    a = tek_cagri(yaz([op], cycles=True), "CYCLE82")
    assert len(a) >= 6
    assert sayi(a[1]) == pytest.approx(RFP, abs=TOL)
    assert sayi(a[2]) == pytest.approx(op.r - RFP, abs=TOL)
    assert sayi(a[3]) == pytest.approx(op.z, abs=TOL)
    assert a[4] == ""
    assert sayi(a[5]) == pytest.approx(op.dwell, abs=1e-9)  # Siemens DTB saniye, Fanuc'taki ms değil


@uygulanmadi
def test_K5_cycle84_hatve_ve_devir():
    """G84 M8 (P = 1,25): PIT = 1.25, SST = kılavuz devri, SDAC ∈ {3, 4, 5}; MPIT boş ya da 8."""
    op = g84()
    a = tek_cagri(yaz([op], cycles=True), "CYCLE84")
    assert len(a) >= 12
    assert sayi(a[0]) == pytest.approx(SAFE_Z, abs=TOL)
    assert sayi(a[1]) == pytest.approx(RFP, abs=TOL)
    assert sayi(a[2]) == pytest.approx(op.r - RFP, abs=TOL)
    assert sayi(a[3]) == pytest.approx(op.z, abs=TOL)
    assert a[4] == ""
    assert sayi(a[6]) in (3, 4, 5)
    assert a[7] in ("", "8")
    assert sayi(a[8]) == pytest.approx(1.25, abs=1e-9)
    assert sayi(a[10]) == pytest.approx(op.rpm, abs=1e-9)


@uygulanmadi
def test_K5_cycle84_m29_yok():
    """Fanuc'un M29 rijit kılavuz satırı Sinumerik çıktısına sızmaz."""
    assert "M29" not in yaz([g84()], cycles=True)


# ---------------------------------------------------------------- K3 okuyucu G83 açılımı


@uygulanmadi
def test_K3_g83_dalma_sayisi_ve_son_dalma_dipte():
    op = g83_k3()
    tps = oku(yaz([op], cycles=True), [op])
    for xy in op.holes:
        z = dalmalar(tps, xy)
        assert len(z) == math.ceil(20 / 6) == 4, z
        assert z[-1] == pytest.approx(-20.0, abs=1e-9)
        assert all(a > b for a, b in zip(z, z[1:], strict=False)), z


@uygulanmadi
def test_K3_g83_ilk_dalma_fdep_sonrakiler_dam():
    """Siemens: ilk delme derinliği FDEP (mutlak), sonraki her dalma DAM kadar, son dalma DP."""
    op = g83_k3()
    text = yaz([op], cycles=True)
    a = tek_cagri(text, "CYCLE83")
    fdep, dam, dp = sayi(a[5]), sayi(a[7]), sayi(a[3])
    beklenen = []
    d = fdep
    while d > dp + 1e-9:
        beklenen.append(d)
        d -= dam
    beklenen.append(dp)
    z = dalmalar(oku(text, [op]), op.holes[0])
    assert z == [pytest.approx(v, abs=TOL) for v in beklenen]


# ---------------------------------------------------------------- K4 gidiş-dönüş


@uygulanmadi
@pytest.mark.parametrize("kind,retract", DELIKLER)
def test_K4_cevrimli_ve_cevrimsiz_ayni_dipler(kind, retract):
    op = dort_delik(kind, retract)
    acik = dipler(oku(yaz([op], cycles=False), [op]))
    cevrim = dipler(oku(yaz([op], cycles=True), [op]))
    ayni_dipler(cevrim, acik)
    assert set(cevrim) == {(round(x, 3), round(y, 3)) for x, y in op.holes}


@uygulanmadi
@pytest.mark.parametrize("op", [g82, g84], ids=["G82", "G84"])
def test_K4_g82_g84_okuma_kanonik_acilimla_ayni_dipler(op):
    """Çevrimsiz Sinumerik G82/G84 yazamadığından referans SPEC 04b kanonik açılımı (to_toolpath)."""
    o = op()
    cevrim = dipler(oku(yaz([o], cycles=True), [o]))
    ayni_dipler(cevrim, dipler([o.to_toolpath()]))


@uygulanmadi
def test_K4_g84_cikis_da_kesme_hareketi():
    """Rijit kılavuz: dipten R'ye çıkış da F'li (G1) hareket; hızlı çıkış dişi bozar."""
    o = g84()
    tps = oku(yaz([o], cycles=True), [o])
    yukari = [
        mv
        for p, mv in gezinti(tps)
        if mv.type is MoveType.LINEAR and mv.end[2] > p[2] + 1e-9 and p[2] == pytest.approx(o.z, abs=TOL)
    ]
    assert len(yukari) == len(o.holes)
    for mv in yukari:
        assert mv.end[2] == pytest.approx(o.r, abs=TOL)
        assert mv.feed == pytest.approx(o.rpm * o.tool.pitch, abs=1e-6)


# ---------------------------------------------------------------- K6 desteklenmeyen parametre


def _degistir(text: str, ad: str, sira: int, deger: str) -> str:
    def f(m: re.Match) -> str:
        a = [x.strip() for x in m.group(1).split(",")]
        while len(a) <= sira:
            a.append("")
        a[sira] = deger
        return f"{ad}({', '.join(a)})"

    yeni = re.sub(rf"\b{ad}\(([^)]*)\)", f, text, count=1)
    assert yeni != text
    return yeni


@uygulanmadi
def test_K6_dpr_dolu_cycle81_camerror():
    op = dort_delik()
    text = _degistir(yaz([op], cycles=True), "CYCLE81", 4, "13")
    with pytest.raises(CamError):
        oku(text, [op])


@uygulanmadi
@pytest.mark.parametrize("vari", ["2", "3"])
def test_K6_vari_0_1_disi_cycle83_camerror(vari):
    op = dort_delik("G83")
    text = _degistir(yaz([op], cycles=True), "CYCLE83", 11, vari)
    with pytest.raises(CamError):
        oku(text, [op])


@uygulanmadi
def test_K6_cevrimli_metin_okunur():
    """Değiştirilmemiş çevrimli metin hatasız okunur (K6 reddi gerçekten parametreden)."""
    for op in (dort_delik("G81"), dort_delik("G83"), g82(), g84()):
        assert oku(yaz([op], cycles=True), [op])
