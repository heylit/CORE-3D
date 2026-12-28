"""SPEC AT3 — soğutma komutları (M8 / M9 / M7): K1–K7.

Testler yalnız AT3 SPEC metninden, `cam/model.py` arayüzünden ve bugünkü post çıktısının biçiminden
(SPEC 30/31/40 altın metinleri) yazıldı; soğutmayı yazacak kod henüz yok.

Ortak kural (SPEC AT3 Kapsam 3): her iş mili başlatmasından hemen sonra `M8` (ya da `M7`), her `M5` ve program
sonundan (`M30`) hemen önce `M9`; devir değişimi soğutmayı yinelemez. Metin düzeyinde şöyle denetlenir:

- Program sözcük akışına çevrilir (yorumlar ve satır numaraları atılır). Bir satır içinde önce "blok
  başı" sözcükleri (M3/M4/M7/M8), sonra hareket, sonra "blok sonu" sözcükleri (M9/M5/M30) yazıldıkları
  sırayla işlenir. Böylece `L … FMAX M3 M8` (Heidenhain) ve ayrı satırda `M8` aynı ölçüde geçer.
- Durum makinesi: iş mili açık/kapalı, soğutma açık/kapalı. `M8` yalnız iş mili açıkken ve soğutma kapalıyken,
  `M9` yalnız soğutma açıkken; `M5` / `M30` anında soğutma kapalı; her kesme hareketi soğutma açıkken.
- "Hemen": `M8`, iş milini açan sözcükle aynı satırda ya da bir sonraki satırda; her `M9`'u aynı satırda
  ya da bir sonraki satırda `M5` / `M30` izler (`M5` ardından gelen `M30` ikinci bir `M9` istemez: K2).

Kesme hareketi: ISO/Sinumerik/torna'da modal G1/G2/G3 (ya da G81/G83 çevrimi, G80'e dek) altında eksen sözcüğü
taşıyan satır; Heidenhain'de `FMAX` içermeyen `L` satırı ile `C` / `CR` / `CT` satırları.
"""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from cam.gcode import FANUC, GRBL, read, write
from cam.model import CamError, Toolpath
from cam.post import builtin_machines, post, post_lathe, read_program
from tests.cam.post31_ortak import KURULUM, L, drill
from tests.cam.post_ortak import altin_yol, takim
from tests.cam.test_post_lathe import TC, boy, kurulum, ttool
from tests.cam.test_post_lathe import _ornek as torna_ornek

AT3 = pytest.mark.xfail(strict=True, reason="SPEC AT3: soğutma (coolant=) henüz uygulanmadı")

FREZE = [
    "ORNEK-FANUC-DIK",
    "ORNEK-HAAS-DIK",
    "ORNEK-SINUMERIK-DIK",
    "ORNEK-HEIDENHAIN-DIK",
    "ORNEK-GRBL-ROUTER",
]
M7_DILLERI = ["ORNEK-FANUC-DIK", "ORNEK-HAAS-DIK", "ORNEK-SINUMERIK-DIK", "ORNEK-HEIDENHAIN-DIK"]
SAFE = dict(safe_z=5.0)


# ------------------------------------------------------------------ iş verisi (uydurma)


def uc_takim() -> list:
    """3 takım, 3 iş mili başlatması: iki kontur (T1 5000, T2 4000) + bir delik op'u (T3 3000, G81)."""
    t = [takim(i, L=L) for i in (1, 2, 3)]
    return [
        replace(altin_yol(t[0]), rpm=5000.0),
        replace(altin_yol(t[1]), name="b", rpm=4000.0),
        replace(drill("G81", "G98"), tool=t[2], rpm=3000.0),
    ]


def ayni_takim_iki_devir() -> list[Toolpath]:
    """K4: aynı takım (T1), devri değişen iki op."""
    t = takim(1, L=L)
    return [replace(altin_yol(t), rpm=5000.0), replace(altin_yol(t), name="b", rpm=3500.0)]


def araclar(ops) -> dict:
    return {op.tool.id: op.tool for op in ops}


def makine(ad: str):
    return builtin_machines()[ad]


def torna_uc() -> list[Toolpath]:
    """Torna: 3 takım, 3 iş mili başlatması."""
    return [
        boy(100.0, tool=ttool(1)),
        boy(90.0, tool=ttool(2), rpm=1200.0, name="b"),
        boy(80.0, tool=ttool(3), rpm=800.0, name="c"),
    ]


def torna_ayni_takim() -> list[Toolpath]:
    """K6/K4: aynı torna takımı, devri değişen iki op (yazıcı ikinci kez `S… M3` yazar)."""
    return [boy(100.0), boy(90.0, rpm=1500.0, name="b")]


# ------------------------------------------------------------------ metin çözümleme


_YORUM = re.compile(r"\([^()]*\)|;.*$")
_NUM = re.compile(r"^(N\d+|\d+)\s+")
_EKSEN = re.compile(r"^[XYZ][-+]?[\d.]")
_BAS = {"M3", "M4", "M7", "M8"}
_SON = {"M9", "M5", "M30"}


def _m(tok: str) -> str | None:
    """'M03' → 'M3'; M sözcüğü değilse None."""
    m = re.fullmatch(r"M0*(\d+)", tok)
    return None if m is None else f"M{m.group(1)}"


def satir_sozcukleri(text: str) -> list[list[str]]:
    """Her anlamlı satırın sözcükleri (yorum, satır no, `%` ve boş satırlar atılır)."""
    out = []
    for raw in text.splitlines():
        s = _YORUM.sub("", raw).strip()
        if not s or s == "%":
            continue
        s = _NUM.sub("", s)
        toks = s.split()
        if toks:
            out.append(toks)
    return out


def _kesme_mi_heidenhain(toks: list[str]) -> bool:
    if toks[0] == "L":
        return "FMAX" not in toks
    return toks[0] in ("C", "CR", "CT")


class _Iso:
    """ISO / Sinumerik / torna için modal hareket izleyici."""

    def __init__(self) -> None:
        self.modal = 0

    def kesme_mi(self, toks: list[str]) -> bool:
        g53 = False
        for t in toks:
            g = re.fullmatch(r"G0*(\d+)", t)
            if g is None:
                continue
            n = int(g.group(1))
            if n == 53:
                g53 = True
            elif n in (0, 1, 2, 3, 81, 82, 83, 73):
                self.modal = n
            elif n == 80:
                self.modal = 0
        if g53:
            return False
        return self.modal != 0 and any(_EKSEN.match(t) for t in toks)


def denetle(text: str, kod: str = "M8", heidenhain: bool = False) -> None:
    """Modül başındaki kuralı uygular; ihlalde AssertionError (satır sırası ile)."""
    satirlar = satir_sozcukleri(text)
    iso = _Iso()
    mil = sogutma = False
    son_mil_acma = -10  # iş milini kapalıdan açan son satır
    m9_satiri: int | None = None  # henüz M5/M30 ile kapanmamış M9 satırı
    for i, toks in enumerate(satirlar):
        assert m9_satiri is None or i - m9_satiri <= 1, f"satır {m9_satiri}: M9'u hemen M5/M30 izlemiyor"
        ms = [_m(t) for t in toks]
        bas = [m for m in ms if m in _BAS]
        son = [m for m in ms if m in _SON]
        for m in bas:
            if m in ("M3", "M4"):
                if not mil:
                    son_mil_acma = i
                mil = True
            else:
                assert m == kod, f"satır {i}: beklenmeyen {m} (beklenen {kod}): {toks}"
                assert mil, f"satır {i}: {m} iş mili kapalıyken: {toks}"
                assert not sogutma, f"satır {i}: soğutma zaten açıkken yinelenen {m}: {toks}"
                assert i - son_mil_acma <= 1, f"satır {i}: {m} iş mili başlatmasından hemen sonra değil"
                sogutma = True
        kesme = _kesme_mi_heidenhain(toks) if heidenhain else iso.kesme_mi(toks)
        if kesme:
            assert sogutma, f"satır {i}: soğutma kapalıyken kesme hareketi: {toks}"
        for m in son:
            if m == "M9":
                assert sogutma, f"satır {i}: soğutma kapalıyken M9: {toks}"
                sogutma = False
                m9_satiri = i
            else:
                assert not sogutma, f"satır {i}: {m} öncesinde M9 yok: {toks}"
                if m == "M5":
                    mil = False
        if any(m in ("M5", "M30") for m in son):
            m9_satiri = None
    assert not sogutma, "program soğutma açık bitti"
    assert m9_satiri is None, "son M9'u M5/M30 izlemiyor"


def say(text: str, kod: str) -> int:
    return sum(1 for toks in satir_sozcukleri(text) for t in toks if _m(t) == kod)


def sogutmasiz(text: str) -> None:
    for kod in ("M7", "M8", "M9"):
        assert say(text, kod) == 0, f"coolant=None çıktısında {kod} var"


# ------------------------------------------------------------------ Coolant bloğu


@AT3
def test_coolant_blogu():
    """Kapsam 1: `Coolant(kod)` bloğu `cam/post/blocks.py`'de; kod `"M8"`, `"M7"` ya da `None` (M9)."""
    from cam.post.blocks import Coolant

    assert Coolant("M8").kod == "M8"
    assert Coolant("M7").kod == "M7"
    assert Coolant(None).kod is None


# ------------------------------------------------------------------ K1: varsayılan değişmez


@AT3
@pytest.mark.parametrize("ad", FREZE)
def test_K1_none_bayt_bayt_ayni(ad):
    """K1: `coolant=None` çıktısı parametresiz çıktıyla bayt bayt aynı; M7/M8/M9 yok."""
    ops = uc_takim()
    m = makine(ad)
    eski = post(ops, m, KURULUM, **SAFE)
    assert post(ops, m, KURULUM, coolant=None, **SAFE) == eski
    sogutmasiz(eski)


@AT3
def test_K1_torna_none_bayt_bayt_ayni():
    """K1 (torna): `post_lathe(..., coolant=None)` parametresiz çıktıyla aynı."""
    m = torna_ornek()
    ops = torna_uc()
    eski = post_lathe(ops, m, kurulum(), "M3", TC)
    assert post_lathe(ops, m, kurulum(), "M3", TC, coolant=None) == eski
    sogutmasiz(eski)


# ------------------------------------------------------------------ K2 + K3: sayı ve sıra


@AT3
@pytest.mark.parametrize("ad", FREZE)
def test_K2_K3_uc_takim_m8(ad):
    """K2: 3 iş mili başlatması → 3 M8, 3 M9. K3: sıra kuralı (modül başı)."""
    text = post(uc_takim(), makine(ad), KURULUM, coolant="M8", **SAFE)
    assert say(text, "M8") == 3
    assert say(text, "M9") == 3
    assert say(text, "M7") == 0
    denetle(text, "M8", heidenhain=ad == "ORNEK-HEIDENHAIN-DIK")


@AT3
@pytest.mark.parametrize("ad", M7_DILLERI)
def test_K2_K3_uc_takim_m7(ad):
    """Kapsam 1/4: `coolant="M7"` (sis) aynı kuralla `M7` yazar; `M8` yazmaz."""
    text = post(uc_takim(), makine(ad), KURULUM, coolant="M7", **SAFE)
    assert say(text, "M7") == 3
    assert say(text, "M9") == 3
    assert say(text, "M8") == 0
    denetle(text, "M7", heidenhain=ad == "ORNEK-HEIDENHAIN-DIK")


# ------------------------------------------------------------------ K4: devir değişimi


@AT3
@pytest.mark.parametrize("ad", FREZE)
def test_K4_ayni_takim_tek_m8(ad):
    """K4: aynı takımla devri değişen iki op → tek M8, tek M9."""
    text = post(ayni_takim_iki_devir(), makine(ad), KURULUM, coolant="M8", **SAFE)
    assert say(text, "M8") == 1
    assert say(text, "M9") == 1
    denetle(text, "M8", heidenhain=ad == "ORNEK-HEIDENHAIN-DIK")


# ------------------------------------------------------------------ K5: gidiş-dönüş


@AT3
@pytest.mark.parametrize("ad", FREZE)
@pytest.mark.parametrize("kod", ["M8", "M7"])
def test_K5_gidis_donus(ad, kod):
    """K5: soğutmalı programın okunuşu soğutmasız programınkiyle aynı (okuyucu M7/M8/M9'u yola yansıtmaz)."""
    if kod == "M7" and ad not in M7_DILLERI:
        pytest.skip("GRBL'de M7 izni profile bağlı (SPEC AT3 Kapsam 4)")
    ops = uc_takim()
    m = makine(ad)
    tools = araclar(ops)
    bos = read_program(post(ops, m, KURULUM, **SAFE), m, tools)
    sogutmali = read_program(post(ops, m, KURULUM, coolant=kod, **SAFE), m, tools)
    assert sogutmali == bos


# ------------------------------------------------------------------ K6: torna


@AT3
@pytest.mark.parametrize("mil", ["M3", "M4"])
def test_K6_torna_uc_takim(mil):
    """K6 (K2 + K3): torna, 3 takım → 3 M8, 3 M9; sıra kuralı."""
    text = post_lathe(torna_uc(), torna_ornek(), kurulum(), mil, TC, coolant="M8")
    assert say(text, "M8") == 3
    assert say(text, "M9") == 3
    denetle(text, "M8")


@AT3
def test_K6_torna_devir_degisimi_tek_m8():
    """K6 (K4): aynı torna takımı, iki devir → yazıcı iki kez M3 yazar ama tek M8, tek M9."""
    text = post_lathe(torna_ayni_takim(), torna_ornek(), kurulum(), "M3", TC, coolant="M8")
    assert say(text, "M8") == 1
    assert say(text, "M9") == 1
    denetle(text, "M8")


@AT3
@pytest.mark.parametrize("kod", ["M8", "M7"])
def test_K6_torna_gidis_donus(kod):
    """K6 (K5): `read_lathe` soğutmalı ve soğutmasız torna programını aynı okur."""
    from cam.gcode.lathe import read_lathe

    ops = torna_uc()
    m = torna_ornek()
    tools = {op.tool.id: op.tool for op in ops}
    bos = read_lathe(post_lathe(ops, m, kurulum(), "M3", TC), tools, spindle="M3")
    sogutmali = read_lathe(post_lathe(ops, m, kurulum(), "M3", TC, coolant=kod), tools, spindle="M3")
    assert sogutmali == bos


# ------------------------------------------------------------------ K7: geçersiz değer


@AT3
@pytest.mark.parametrize("ad", FREZE)
@pytest.mark.parametrize("kod", ["M88", "M9", ""])
def test_K7_gecersiz_kod(ad, kod):
    """K7: `"M7"` / `"M8"` / `None` dışı değer → CamError."""
    with pytest.raises(CamError):
        post(uc_takim(), makine(ad), KURULUM, coolant=kod, **SAFE)


@AT3
@pytest.mark.parametrize("kod", ["M88", "M9", ""])
def test_K7_torna_gecersiz_kod(kod):
    """K7 (torna): `post_lathe(..., coolant=<geçersiz>)` → CamError."""
    with pytest.raises(CamError):
        post_lathe(torna_uc(), torna_ornek(), kurulum(), "M3", TC, coolant=kod)


# ----------------------------------------------------------- cam.gcode.write (Tezgah Freze / Plan yolu)
# Tezgah'ın Freze ve Plan programları post() değil cam.gcode.write ile yazılır; aynı `coolant=` kuralı
# (koordinatör isteği, AT11 ile uyum). Lehçeler: GRBL ve FANUC.

DILLER = {"grbl": GRBL, "fanuc": FANUC}


@AT3
@pytest.mark.parametrize("dil", list(DILLER))
def test_write_K1_none_bayt_bayt_ayni(dil):
    """K1 (write): `write(..., coolant=None)` parametresiz çıktıyla bayt bayt aynı; M7/M8/M9 yok."""
    ops = uc_takim()
    eski = write(ops, DILLER[dil], safe_z=5.0)
    assert write(ops, DILLER[dil], safe_z=5.0, coolant=None) == eski
    sogutmasiz(eski)


@AT3
@pytest.mark.parametrize("dil", list(DILLER))
def test_write_K2_K3_K4(dil):
    """K2–K4 (write): 3 takım → 3 M8 / 3 M9, sıra kuralı; aynı takım iki devir → tek M8."""
    d = DILLER[dil]
    text = write(uc_takim(), d, safe_z=5.0, coolant="M8")
    assert say(text, "M8") == 3 and say(text, "M9") == 3
    denetle(text, "M8")
    text = write(ayni_takim_iki_devir(), d, safe_z=5.0, coolant="M8")
    assert say(text, "M8") == 1 and say(text, "M9") == 1
    denetle(text, "M8")


@AT3
@pytest.mark.parametrize("dil", list(DILLER))
def test_write_K5_gidis_donus(dil):
    """K5 (write): `read(write(..., coolant="M8"))` soğutmasız okunuşla aynı."""
    ops = uc_takim()
    d = DILLER[dil]
    tools = araclar(ops)
    sogutmali = read(write(ops, d, safe_z=5.0, coolant="M8"), tools, d)
    assert sogutmali == read(write(ops, d, safe_z=5.0), tools, d)


@AT3
@pytest.mark.parametrize("kod", ["M88", "M9", ""])
def test_write_K7_gecersiz_kod(kod):
    """K7 (write): geçersiz kod → CamError."""
    with pytest.raises(CamError):
        write(uc_takim(), FANUC, safe_z=5.0, coolant=kod)
