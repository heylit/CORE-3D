"""SPEC AT5 — Heidenhain delik çevrimleri (CYCL DEF 200 / 203 / 207), K1–K5 ve okuyucu hataları.

Testler yalnız SPEC AT5 metninden (AT4 K4 ölçütü dahil), SPEC 31 / SPEC 04b test yardımcılarından ve
HEIDENHAIN kılavuz tablolarından yazıldı; `cam/post/` biçimleyici ve okuyucu gövdeleri tasarım için
okunmadı (yalnız bugünkü çıktının özeti alındı: K1 koruması).

Kılavuz (TNC 620 / 640 "Cycle Programming", manualslib sayfaları 73–74, 80, 84, 118–120):
- 200 DRILLING: Q200 güvenlik mesafesi (artımsal, ≥ 0), Q201 derinlik (yüzeye göre, işareti yön; − aşağı),
  Q206 dalma ilerlemesi, Q202 dalma derinliği (≥ derinlik → tek dalma), Q210 üstte bekleme,
  Q203 yüzey koordinatı (mutlak), Q204 2. güvenlik mesafesi (artımsal, ≥ 0), Q211 dipte bekleme,
  Q395 derinlik referansı (0 = takım ucu). Çevrim sonunda FMAX ile Q200'e, verilmişse Q204'e çıkar.
- 203 UNIVERSAL DRILLING: 200'ünkilere ek Q212 azalma, Q213 geri çekmeden önce talaş kırma sayısı,
  Q205 en küçük dalma, Q208 geri çekme ilerlemesi, Q256 talaş kırma geri çekmesi. Talaş kırmasız
  (Q213 = 0) her dalmadan sonra Q200'e çıkar, deliğe FMAX ile döner; dalmalar yüzeyden (Q203) ölçülür.
- 207 RIGID TAPPING: Q200, Q201 (diş derinliği), Q239 hatve (+ sağ, − sol), Q203, Q204. Tek hareketle
  dibe iner, iş mili döner, Q200'e (verilmişse Q204'e) çıkar. İlerleme yazılmaz: F = S · |Q239|
  [Çıkarım: kılavuz sayfası bunu açıkça yazmıyor; SPEC 04b G84 açılımı F = S · P].
- Pozitif derinlik çevrimi yukarı çevirir (kılavuz: "reverses calculation of the pre-positioning"):
  sessiz hata kuralıyla okuyucu bunu CamError sayar.

Yorumlar (SPEC metninin açık bırakdığı yerler, testlerin okuması):
- RFP (yüzey) planın bilgisi değil: yazıcı Q203'ü serbest seçebilir. Testler yalnız değişmezleri
  sınar: Q203 + Q200 = R, Q203 + Q201 = dip, G98 → Q203 + Q204 = başlangıç Z'si, G99 → Q204 ≤ Q200.
- "Delik konumları `L X.. Y.. R0 FMAX M99`": her delik bir M99 satırı; konumlar okuyucudan denetlenir.
- Q satırları gerçek TNC biçiminde (`~` ile süren numarasız satırlar, `;YORUM`) olabilir; okuyucu
  testleri bu biçimle elle yazılmış programı okur. Q395 = 1 (silindirik kısma göre derinlik) uç
  boyu kadar kayma getirir: desteklenmeyen değer → CamError.
- K3 "4 dalma" = aşağı yönlü kesme (G1) hareketi sayısı; geri dönüşler (FMAX / Q208) sayılmaz.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import replace

import pytest

from cam.model import CamError, MoveType, Toolpath
from cam.post import post, read_program
from tests.cam.cevrimler_ortak import kilavuz, ornek_a, ornek_b, punta
from tests.cam.post31_ortak import DELIKLER, HEI_M, KURULUM, TOL, altin, drill, satirlar
from tests.cam.post_ortak import altin_yol, takim, tutucu

XFAIL = pytest.mark.xfail(strict=True, reason="SPEC AT5: Heidenhain çevrimleri henüz uygulanmadı")

G0, G1 = MoveType.RAPID, MoveType.LINEAR
_Q = re.compile(r"Q(\d+)\s*=\s*([+-]?(?:\d+\.?\d*|\.\d+))")
_NO = re.compile(r"^\d+ ")


# ---------------------------------------------------------------- yardımcılar


def tutuculu(t):
    """Ölçü boyu 100 olan kopya (Z kursu denetimi boy ister)."""
    return replace(t, stickout=40.0, holder=tutucu(60.0))


def kilavuz_op(retract: str = "G98", holes=None):
    """SPEC 04b Örnek B: M8 × 1,25, rpm 500 (F = 625), z = −15,75, r = 2, start Z 5."""
    op = ornek_b(retract, holes)
    op.tool = tutuculu(kilavuz())
    return op


def punta_op(retract: str = "G98"):
    """SPEC 04b Örnek A: G82, bekleme 0,5 s, z = −3, r = 2, iki delik."""
    op = ornek_a(retract)
    op.tool = tutuculu(punta())
    return op


def dort_delik(kind: str = "G81", retract: str = "G98"):
    return replace(drill(kind, retract), holes=[(10.0, 10.0), (30.0, 10.0), (30.0, 25.0), (10.0, 25.0)])


def g83_20_6():
    """K3: derinlik 20 (R = 0, dip −20), Q = 6."""
    return replace(drill("G83", "G98"), z=-20.0, r=0.0, q=6.0)


def cikti(ops, cycles: bool = True) -> str:
    return post(ops, altin(HEI_M), KURULUM, safe_z=5.0, cycles=cycles)


def oku(text: str, op) -> Toolpath:
    got = read_program(text, altin(HEI_M), {op.tool.id: op.tool})
    assert len(got) == 1
    got[0].validate()
    return got[0]


def icerik(satir: str) -> str:
    return _NO.sub("", satir.strip(), count=1)


def cevrimler(text: str, no: int) -> list[dict[int, float]]:
    """Her `CYCL DEF <no>` bloğunun Q değerleri. Q'lar başlıktan sonraki, içeriği `Q` ile başlayan
    satırlardan (numaralı ya da numarasız devam satırı) okunur; yorum (`;...`) ve `~` atlanır."""
    ls = satirlar(text)
    out = []
    for i, s in enumerate(ls):
        if not re.match(rf"CYCL DEF {no}\b", icerik(s)):
            continue
        q: dict[int, float] = {}
        for t in ls[i + 1 :]:
            c = icerik(t).split(";", 1)[0].strip()
            if not c.startswith("Q"):
                break
            m = _Q.match(c)
            assert m is not None, f"Q satırı çözülemedi: {t!r}"
            n = int(m.group(1))
            assert n not in q, f"Q{n} iki kez"
            q[n] = float(m.group(2))
        out.append(q)
    return out


def m99_satirlari(text: str) -> list[str]:
    return [icerik(s) for s in satirlar(text) if re.search(r"\bM99\b", s)]


def kesmeler(tp: Toolpath) -> list[tuple[float, float, float]]:
    """Aşağı yönlü kesme (G1) hareketlerinin bitiş noktaları (dalmalar)."""
    out, p = [], tp.start
    for m in tp.moves:
        if m.type is G1 and m.end[2] < p[2] - 1e-12:
            out.append(tuple(m.end))
        p = m.end
    return out


def delik_dipleri(tp: Toolpath) -> list[tuple[float, float, float]]:
    """K4 ölçütü: her deliğin (x, y) konumu ve oradaki en derin kesme Z'si, açılış sırasıyla."""
    out: list[list[float]] = []
    for x, y, z in kesmeler(tp):
        if out and abs(out[-1][0] - x) <= TOL and abs(out[-1][1] - y) <= TOL:
            out[-1][2] = min(out[-1][2], z)
        else:
            out.append([x, y, z])
    return [tuple(v) for v in out]


def ayni(a, b) -> None:
    assert len(a) == len(b), (a, b)
    for p, q in zip(a, b, strict=True):
        assert max(abs(u - v) for u, v in zip(p, q, strict=True)) <= TOL, (p, q)


def donus_z(op) -> float:
    """Dönüş düzlemi: G98 → başlangıç Z'si, G99 → R (SPEC 04; DwellDrillOp / TapOp'ta `z_ret` yok)."""
    return op.start[2] if op.retract == "G98" else op.r


def xy_hareketleri_donus_duzleminde(tp: Toolpath, z_ret: float) -> None:
    """XY'yi değiştiren her hareketin iki ucu da dönüş düzleminde ya da üstünde."""
    p = tp.start
    for m in tp.moves:
        if abs(m.end[0] - p[0]) > TOL or abs(m.end[1] - p[1]) > TOL:
            assert m.type is G0, f"XY kesme hareketi: {p} → {m.end}"
            assert min(p[2], m.end[2]) >= z_ret - TOL, f"XY hareketi dönüş düzleminin altında: {p} → {m.end}"
        p = m.end


def degismezler(q: dict[int, float], op) -> None:
    """Q200/Q201/Q203/Q204 ile planın R, dip ve dönüş düzlemi (SPEC AT5 Kapsam; kılavuz aralıkları)."""
    assert q[200] >= 0 and q[204] >= 0
    assert q[201] < 0
    assert abs(q[203] + q[200] - op.r) <= TOL
    assert abs(q[203] + q[201] - op.z) <= TOL  # K2: Q201 = −(RFP − DP)
    if op.retract == "G98":
        assert abs(q[203] + q[204] - op.start[2]) <= TOL
    else:
        assert q[204] <= q[200] + TOL


# ---------------------------------------------------------------- K1: cycles=False bayt bayt aynı

# Bugünkü çıktının SHA-256 özeti (CORE-3D main c66d5ba, `post(..., safe_z=5.0)`, altın profil).
# Eşleşmezse varsayılan / cycles=False çıktısı değişmiştir: K1 ihlali (özeti güncellemek çözüm değil).
OZET = {
    "G81-G98": "3f44ef4536a995fbb9a9a5fea35250f2df1cc1eee914d4ec566254ba6fc3d3ff",
    "G81-G99": "de649d4c31bfbb6a382273b30f821ada3db890157b5b2157ea5ecce0a097dd1d",
    "G83-G98": "41ce37221a7e364766b1034cee18476388c26dc63cc64bc41cc69461ef17bd55",
    "G83-G99": "638012f56ede807c4ff5e6e0123ce11b5d47adfe199cbf7c7b5978fc8829e084",
    "yol": "a9f21b4d78c7765545c8dc3e59c19dbbb92f31ee1b8821fac8cddbf8543be155",
}


def k1_ops(ad: str):
    if ad == "yol":
        return [altin_yol(takim(1, L=100.0))]
    kind, retract = ad.split("-")
    return [drill(kind, retract)]


def ozet(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize("ad", list(OZET))
def test_K1_bugunku_cikti_korunuyor(ad):
    """Koruma (bugün yeşil): varsayılan çıktı main'dekiyle bayt bayt aynı."""
    out = post(k1_ops(ad), altin(HEI_M), KURULUM, safe_z=5.0)
    assert ozet(out) == OZET[ad]


@XFAIL
@pytest.mark.parametrize("ad", list(OZET))
def test_K1_cycles_false_bayt_bayt_ayni(ad):
    out = post(k1_ops(ad), altin(HEI_M), KURULUM, safe_z=5.0, cycles=False)
    assert ozet(out) == OZET[ad]
    assert "M99" not in out and not re.search(r"CYCL DEF 20\d", out)


def test_K1_cevrimsiz_kilavuz_bugun_reddediliyor():
    """Koruma (bugün yeşil): çevrimsiz Heidenhain kılavuz çekemez."""
    with pytest.raises(CamError):
        post([kilavuz_op()], altin(HEI_M), KURULUM, safe_z=5.0)


def test_K1_cevrimsiz_G82_bugun_reddediliyor():
    """Koruma (bugün yeşil): çevrimsiz Heidenhain G82 yazamıyor (Dwell bloğu, SPEC 31 açılımı)."""
    with pytest.raises(CamError):
        post([punta_op()], altin(HEI_M), KURULUM, safe_z=5.0)


@XFAIL
def test_K1_cycles_false_G82_ve_kilavuz_bugunku_gibi():
    """cycles=False bugünkü davranış: G82 ve G84 CamError; aynı op'lar çevrimle yazılır."""
    with pytest.raises(CamError):
        post([punta_op()], altin(HEI_M), KURULUM, safe_z=5.0, cycles=False)
    assert "CYCL DEF 200" in cikti([punta_op()])


@XFAIL
def test_K1_cycles_false_kilavuz_reddediliyor():
    with pytest.raises(CamError):
        post([kilavuz_op()], altin(HEI_M), KURULUM, safe_z=5.0, cycles=False)
    assert "CYCL DEF 207" in cikti([kilavuz_op()])  # aynı op çevrimle yazılır


# ---------------------------------------------------------------- K2: CYCL DEF 200


@XFAIL
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K2_dort_delik_tek_cevrim_dort_M99(retract):
    op = dort_delik("G81", retract)
    out = cikti([op])
    q = cevrimler(out, 200)
    assert len(q) == 1, "tam bir CYCL DEF 200"
    assert out.count("CYCL DEF") == 2  # 247 DATUM SETTING + 200
    m99 = m99_satirlari(out)
    assert len(m99) == 4
    for s in m99:
        t = s.split()
        assert t[0] == "L" and "R0" in t and "FMAX" in t, s
        assert not any(w.startswith("F") and w != "FMAX" for w in t), s
    ls = [icerik(s) for s in satirlar(out)]
    i200 = next(i for i, s in enumerate(ls) if s.startswith("CYCL DEF 200"))
    i99 = next(i for i, s in enumerate(ls) if re.search(r"\bM99\b", s))
    assert i200 < i99, "CYCL DEF, ilk M99'dan önce"


@XFAIL
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K2_cevrim_200_q_degerleri(retract):
    op = dort_delik("G81", retract)
    (q,) = cevrimler(cikti([op]), 200)
    degismezler(q, op)
    assert abs(q[201] - (-(q[203] - op.z))) <= TOL  # K2 yazımı
    assert q[206] == pytest.approx(op.feed)
    assert q[202] == pytest.approx(abs(q[201]), abs=TOL)  # tek dalma
    assert q[210] == 0
    assert q[211] == 0  # G81: dipte bekleme yok
    assert q.get(395, 0) == 0  # derinlik takım ucuna göre


@XFAIL
def test_K2_delme_satiri_yok():
    """Çevrimli çıktıda R düzleminin altına inen L satırı yok (delme çevrimde)."""
    op = dort_delik("G81", "G98")
    for s in satirlar(cikti([op])):
        m = re.search(r"\bZ([+-][\d.]+)", icerik(s))
        if icerik(s).startswith("L") and m:
            assert float(m.group(1)) >= op.r - TOL, s


@XFAIL
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K2_G82_bekleme_Q211(retract):
    op = punta_op(retract)
    out = cikti([op])
    (q,) = cevrimler(out, 200)
    degismezler(q, op)
    assert q[211] == pytest.approx(op.dwell)
    assert q[206] == pytest.approx(op.feed)
    assert len(m99_satirlari(out)) == len(op.holes)


@XFAIL
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K2_okuyucu_200_acilimi(retract):
    op = dort_delik("G81", retract)
    tp = oku(cikti([op]), op)
    k = kesmeler(tp)
    ayni(k, [(x, y, op.z) for x, y in op.holes])  # her delikte tek dalma, dibe
    feeds = [m.feed for m in tp.moves if m.type is G1]
    assert feeds and all(f == pytest.approx(op.feed) for f in feeds)
    xy_hareketleri_donus_duzleminde(tp, donus_z(op))


# ---------------------------------------------------------------- K3: CYCL DEF 203

PGM_203 = """\
0 BEGIN PGM 7 MM
1 TOOL CALL 1 Z S6000
2 L X+0 Y+0 Z+50 R0 FMAX M3
3 CYCL DEF 203 UNIVERSAL DRILLING ~
  Q200=+2    ;SET-UP CLEARANCE ~
  Q201=-20   ;DEPTH ~
  Q206=+150  ;FEED RATE FOR PLNGNG ~
  Q202=+6    ;PLUNGING DEPTH ~
  Q210=+0    ;DWELL TIME AT TOP ~
  Q203=+0    ;SURFACE COORDINATE ~
  Q204=+50   ;2ND SET-UP CLEARANCE ~
  Q212=+0    ;DECREMENT ~
  Q213=+0    ;NR OF BREAKS ~
  Q205=+0    ;MIN. PLUNGING DEPTH ~
  Q211=+0    ;DWELL TIME AT DEPTH ~
  Q208=+99999 ;RETRACTION FEED RATE ~
  Q256=+0.2  ;DIST. FOR CHIP BRKNG ~
  Q395=+0    ;DEPTH REFERENCE
4 L X+10 Y+10 R0 FMAX M99
5 L Z+50 R0 FMAX M30
6 END PGM 7 MM
"""


def tek_takim():
    return replace(drill("G83", "G98"), holes=[(10.0, 10.0)])


@XFAIL
def test_K3_elle_yazilmis_203_dort_dalma():
    """Kılavuz tanımıyla: dalmalar yüzeyden Q202 adımla, son dalma tam Q203 + Q201."""
    tp = oku(PGM_203, tek_takim())
    k = kesmeler(tp)
    assert len(k) == 4  # ⌈20 / 6⌉
    for (x, y, z), beklenen in zip(k, [-6.0, -12.0, -18.0, -20.0], strict=True):
        assert (x, y) == (10.0, 10.0)
        assert abs(z - beklenen) <= 1e-9
    assert tp.moves[-1].end[2] == pytest.approx(50.0)  # program sonu Z+50
    xy_hareketleri_donus_duzleminde(tp, 50.0)  # dönüş: Q203 + Q204 = 50


@XFAIL
def test_K3_yazici_203_q_degerleri():
    op = g83_20_6()
    out = cikti([op])
    assert not cevrimler(out, 200)
    (q,) = cevrimler(out, 203)
    degismezler(q, op)
    assert q[202] == pytest.approx(6.0)
    assert q[212] == 0 and q[213] == 0  # azalma yok, her dalmada tam geri çekme
    assert q[206] == pytest.approx(op.feed)
    assert q.get(395, 0) == 0
    assert len(m99_satirlari(out)) == len(op.holes)


@XFAIL
def test_K3_yazici_okuyucu_dort_dalma():
    op = g83_20_6()
    out = cikti([op])
    (q,) = cevrimler(out, 203)
    n = math.ceil((q[203] - op.z) / q[202] - 1e-12)
    tp = oku(out, op)
    for x, y in op.holes:
        k = [p for p in kesmeler(tp) if abs(p[0] - x) <= TOL and abs(p[1] - y) <= TOL]
        assert len(k) == n
        assert abs(k[-1][2] - op.z) <= 1e-9, "son dalma dipte"
        assert all(a[2] > b[2] for a, b in zip(k, k[1:], strict=False)), "dalmalar derinleşir"
    assert n == math.ceil(abs(q[201]) / 6.0 - 1e-12)  # dalmalar yüzeyden (Q203) Q202 adımla
    xy_hareketleri_donus_duzleminde(tp, donus_z(op))


# ---------------------------------------------------------------- K4: gidiş-dönüş


@XFAIL
@pytest.mark.parametrize("kind,retract", DELIKLER)
def test_K4_cevrimli_cevrimsiz_ayni_dipler(kind, retract):
    op = drill(kind, retract)
    a = oku(cikti([op], cycles=True), op)
    b = oku(cikti([op], cycles=False), op)
    ayni(delik_dipleri(a), delik_dipleri(b))
    ayni(delik_dipleri(a), [(x, y, op.z) for x, y in op.holes])
    assert abs(a.moves[-1].end[2] - b.moves[-1].end[2]) <= TOL


@XFAIL
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K4_G82_gidis_donus(retract):
    """Çevrimsiz G82 bugün yazılamadığından referans kanonik açılımdır (SPEC 04b)."""
    op = punta_op(retract)
    a = oku(cikti([op], cycles=True), op)
    ayni(delik_dipleri(a), delik_dipleri(op.to_toolpath()))
    xy_hareketleri_donus_duzleminde(a, donus_z(op))


@XFAIL
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K4_karisik_program(retract):
    """Freze yolu + iki çevrim: çevrimler birbirine karışmaz, her op kendi yolunu verir."""
    ops = [altin_yol(takim(1, L=100.0)), dort_delik("G81", retract), replace(g83_20_6(), retract=retract)]
    ops[2].tool = takim(2, L=100.0)
    out = cikti(ops)
    assert len(cevrimler(out, 200)) == 1 and len(cevrimler(out, 203)) == 1
    assert len(m99_satirlari(out)) == 4 + len(ops[2].holes)
    m = altin(HEI_M)
    tools = {1: ops[0].tool, 2: ops[2].tool}
    a = read_program(out, m, tools)
    b = read_program(cikti(ops, cycles=False), m, tools)
    assert len(a) == len(b)
    for p, q in zip(a, b, strict=True):
        ayni(delik_dipleri(p), delik_dipleri(q))


# ---------------------------------------------------------------- K5: CYCL DEF 207


@XFAIL
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K5_207_hatve_ve_degismezler(retract):
    op = kilavuz_op(retract, holes=[(10.0, 10.0), (30.0, 10.0)])
    out = cikti([op])
    (q,) = cevrimler(out, 207)
    assert q[239] == pytest.approx(1.25)  # M8 × 1,25, sağ el (+)
    degismezler(q, op)
    assert not cevrimler(out, 200) and not cevrimler(out, 203)
    assert len(m99_satirlari(out)) == 2


@XFAIL
@pytest.mark.parametrize("retract", ["G98", "G99"])
def test_K5_207_okuyucu_acilimi(retract):
    """SPEC 04b G84 açılımı: dibe G1, R'ye G1 (aynı F = S · P = 625), sonra dönüş düzlemi."""
    op = kilavuz_op(retract, holes=[(10.0, 10.0), (30.0, 10.0)])
    tp = oku(cikti([op]), op)
    ayni(delik_dipleri(tp), [(x, y, op.z) for x, y in op.holes])
    g1 = [m for m in tp.moves if m.type is G1]
    assert len(g1) == 2 * len(op.holes)
    for k, (x, y) in enumerate(op.holes):
        inis, cikis = g1[2 * k], g1[2 * k + 1]
        ayni([inis.end, cikis.end], [(x, y, op.z), (x, y, op.r)])
        assert inis.feed == pytest.approx(625.0) and cikis.feed == pytest.approx(625.0)
    xy_hareketleri_donus_duzleminde(tp, donus_z(op))


@XFAIL
def test_K5_207_gidis_donus_kanonik():
    op = kilavuz_op("G98")
    tp = oku(cikti([op]), op)
    ayni(delik_dipleri(tp), delik_dipleri(op.to_toolpath()))


# ---------------------------------------------------------------- okuyucu: tanınmayan Q → CamError


def _bozuk(eski: str, yeni: str) -> str:
    assert eski in PGM_203
    return PGM_203.replace(eski, yeni)


BOZUK = {
    "bilinmeyen Q": _bozuk("  Q395=+0    ;DEPTH REFERENCE", "  Q395=+0    ;DEPTH REFERENCE ~\n  Q999=+1"),
    "pozitif derinlik": _bozuk("Q201=-20", "Q201=+20"),
    "Q201 yok": _bozuk("  Q201=-20   ;DEPTH ~\n", ""),
    "Q395 = 1": _bozuk("Q395=+0", "Q395=+1"),
    "çevrimsiz M99": PGM_203.replace(PGM_203[PGM_203.index("3 CYCL") : PGM_203.index("4 L")], "")
    .replace("4 L", "3 L")
    .replace("5 L", "4 L")
    .replace("6 END", "5 END"),
}


@XFAIL
@pytest.mark.parametrize("ad", list(BOZUK))
def test_okuyucu_desteklenmeyen_cevrim_CamError(ad):
    """Geçerli program okunur (bugün okunmuyor); tek farkı olan bozuk sürümü 'satır <n>' ile CamError."""
    oku(PGM_203, tek_takim())
    with pytest.raises(CamError, match=r"satır \d+"):
        read_program(BOZUK[ad], altin(HEI_M), {1: tek_takim().tool})
