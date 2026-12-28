"""SPEC 51 — bütün program: çok op'lu gidiş-dönüş, iş sıfırı / `gauge`, `swivel = yok`.

Testler yalnız SPEC 51 metninden, `durum/51-5x-post.md`'deki karar listesinden, `cam/model.py`'den ve
main'deki SPEC 41 / 42 işlevlerinden yazıldı; `cam/post/multiaxis.py`, `format_multiaxis.py` ve
`read_multiaxis.py` gövdeleri okunmadı.

TCP kapalı çıkışın kontrolör anlamı (elle): 41 `forward`'da takım ucu, dönme yokken q + g − L·s'dir. G54'te
takım boyu etkinken programlanan p için uç p + o olmalı; öyleyse kontrolöre girilen iş sıfırı (eksen değeri
olarak) o − g'dir. Takım boyu kapalıyken yazılan sözcük w için eksen değeri q = w + o − g olur.
"""

from __future__ import annotations

import re
from dataclasses import replace

import numpy as np
import pytest

from cam.model import CamError, Kinematics, Move, MoveType, Setup, Stock, ToolLibrary, Toolpath, Wcs
from cam.multiaxis.indexed import from_xyz
from cam.multiaxis.linearize import joint_path, linearize
from cam.post import builtin_machines, post5, read_program5
from tests.cam.post5_ortak import (
    G1,
    KINEMATIKLER,
    TOL_ACI,
    TOL_P,
    D,
    ac_masa,
    aci,
    bc_kafa_masa,
    duz_yol,
    egik_cep,
    eksen,
    kesmeler,
    makine,
    yarim_kure,
)
from tests.cam.post_ortak import takim

ORNEKLER = ("ORNEK-SINUMERIK-5X", "ORNEK-HEIDENHAIN-5X", "ORNEK-FANUC-5X")
T1, T2 = takim(1, L=100.0), takim(2, L=135.0, D=8.0)
KITAPLIK = ToolLibrary([T1, T2])
CERCEVE_1 = from_xyz((10.0, -5.0, -8.0), 20.0, -15.0, 30.0)
CERCEVE_2 = from_xyz((0.0, 0.0, 0.0), -25.0, 10.0, 0.0)
STOK = Stock(-50.0, -50.0, -30.0, 50.0, 50.0, 0.0)
TOL_EKSEN = 2.0 * TOL_ACI + 1e-9  # derece: iki döner açının yuvarlaması
KOL = 1000.0  # mm: test kinematiklerinde uçtan her pivota uzaklığın üst sınırı (masa merkezi, L, gauge)
# TCP kapalı okuma: 3 doğrusal eksen yuvarlaması + iki açının yuvarlaması kadar kol etkisi
TOL_EKLEM = TOL_P + 2.0 * np.radians(TOL_ACI) * KOL


_YORUM = re.compile(r"(?<!\w)\([^)]*\)|;.*$")


def _kod(satir: str) -> str:
    """Satırın yorumsuz metni; `C=DC(…)` ve `CYCLE800(…)` ayraçları yorum değildir."""
    return _YORUM.sub("", satir).upper()


def _kurulum(origin) -> Setup:
    return Setup("bag", Wcs("G54", tuple(origin)), STOK)


def _op(tp: Toolpath, ad: str, tool, rpm: float = 8000.0) -> Toolpath:
    return replace(tp, name=ad, tool=tool, rpm=rpm)


def _karisik() -> list[Toolpath]:
    """3 eksen, 3+2 ve 5 eksen op'lar, iki takım; kip geçişlerinin her iki yönü de var."""
    return [
        _op(duz_yol(), "A", T1),
        _op(egik_cep(CERCEVE_1), "B", T1),
        _op(yarim_kure(seed=1), "C", T1),
        _op(yarim_kure(seed=2), "D", T2, 6000.0),
        _op(egik_cep(CERCEVE_2), "E", T2, 6000.0),
        _op(duz_yol(), "F", T2, 6000.0),
    ]


def _dunya(tp: Toolpath) -> list[tuple[MoveType, int, float | None, np.ndarray, np.ndarray]]:
    """Kesme hareketleri WCS'de: (tür, takım, ilerleme, uç, eksen). Çerçeveli / çerçevesiz aynı biçimde."""
    sonuc = []
    for m in kesmeler(tp):
        p, a = np.array(m.end), eksen(m)
        if tp.frame is not None:
            p, a = tp.frame.to_world(p), tp.frame.to_world_vec(a)
        sonuc.append((m.type, tp.tool.id, m.feed, p, a))
    return sonuc


def _karsilastir(ops, okunan, tol_p: float, tol_a: float = TOL_EKSEN) -> None:
    """Op sınırları okuyucuda birleşebilir: bütün kesme hareketleri program sırasıyla karşılaştırılır."""
    a = [x for tp in ops for x in _dunya(tp)]
    b = [x for tp in okunan for x in _dunya(tp)]
    assert [x[0] for x in b] == [x[0] for x in a]
    assert [x[1] for x in b] == [x[1] for x in a]
    for i, (x, y) in enumerate(zip(a, b, strict=True)):
        assert y[2] == pytest.approx(x[2]), f"hareket {i} ilerleme"
        assert np.linalg.norm(y[3] - x[3]) <= tol_p, f"hareket {i} uç"
        assert aci(y[4], x[4]) <= tol_a, f"hareket {i} eksen"


# yerel yarıçap ≤ 40 mm; çerçeve açılarının yuvarlaması dünya noktasını en çok bu kadar oynatır
TOL_CERCEVE = 2.0 * TOL_P + 3.0 * np.radians(TOL_ACI) * 40.0


# ---------------------------------------------------------------- örnek profiller, çok op'lu program


@pytest.mark.parametrize("ad", ORNEKLER)
def test_ornek_profil_cok_oplu_gidis_donus(ad):
    m = builtin_machines()[ad]
    ops = _karisik()
    metin = post5(ops, m, _kurulum((20.0, -15.0, -400.0)), KITAPLIK)
    okunan = read_program5(metin, m, KITAPLIK)
    _karsilastir(ops, okunan, TOL_CERCEVE, 3.0 * TOL_ACI + 1e-9)
    assert {tp.tool.id: tp.rpm for tp in okunan} == {1: 8000.0, 2: 6000.0}


@pytest.mark.parametrize("dil", ["sinumerik", "heidenhain", "fanuc"])
def test_tcp_acik_program_is_sifirindan_ve_gaugedan_bagimsiz(dil):
    """TCP açık çıkış ucu WCS'de yazar: iş sıfırı ve `gauge` değişince kesme satırları değişmez."""

    def kesme_satirlari(origin, gauge):
        m = makine(dil, replace(ac_masa(), gauge=gauge))
        metin = post5([yarim_kure()], m, _kurulum(origin), KITAPLIK)
        s = [_kod(x) for x in metin.splitlines()]
        return [re.sub(r"^N?\d+ ", "", x) for x in s if re.search(r"\b[AC][ =+-]*(DC\()?\d", x)]

    a = kesme_satirlari((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    assert len(a) >= 20
    assert kesme_satirlari((12.5, -7.25, -300.0), (3.0, -4.0, 20.0)) == a


# ---------------------------------------------------------------- TCP kapalı: iş sıfırı, gauge, takım boyu

_SOZ = re.compile(r"\b([XYZABC])\s*=?\s*(?:DC\()?\s*([+-]?(?:\d+\.?\d*|\.\d+))")


def _eksen_degerleri(metin: str, adlar: tuple[str, str], ofset) -> np.ndarray:
    """G93 kipindeki kesme satırlarının eksen değerleri (X, Y, Z, θ₁, θ₂); kipsel sözcükler taşınır."""
    durum: dict[str, float] = {}
    g93, sonuc = False, []
    for ham in metin.splitlines():
        s = _kod(ham)
        if re.search(r"\bG93\b", s):
            g93 = True
        if re.search(r"\bG94\b", s):
            g93 = False
        if re.search(r"\b(SUPA|G53)\b", s):
            continue
        soz = _SOZ.findall(s)
        durum.update({k: float(v) for k, v in soz})
        if g93 and soz:
            sonuc.append([durum[k] for k in ("X", "Y", "Z", *adlar)])
    q = np.array(sonuc)
    q[:, :3] += np.asarray(ofset)
    return q


GAUGELI = {ad: (lambda f=f: replace(f(), gauge=(3.0, -4.0, 170.0))) for ad, f in KINEMATIKLER.items()}


@pytest.mark.parametrize("kin_ad", list(GAUGELI))
@pytest.mark.parametrize("dil", ["sinumerik", "fanuc"])
def test_tcp_kapali_eksen_degerleri(dil, kin_ad):
    """Tezgâhın gideceği eksen değerleri = 42 `linearize` → `joint_path`; iş sıfırı ve `gauge` ≠ 0."""
    kin: Kinematics = GAUGELI[kin_ad]()
    wcs = Wcs("G54", (12.5, -7.25, -300.0))
    tp = _op(yarim_kure(), "K", T2)
    q = joint_path(linearize(tp, kin, wcs, 135.0, tol_p=1e-3, tol_a=0.05), kin, wcs, 135.0)[1:]
    m = makine(dil, kin, tcp="yok")
    metin = post5([tp], m, _kurulum(wcs.origin), KITAPLIK)
    b = _eksen_degerleri(metin, tuple(r.name for r in kin.rotary), np.subtract(wcs.origin, kin.gauge))
    assert b.shape == q.shape
    # iş sıfırı yorumu da 3 ondalıkla yazılabilir: konumda iki yuvarlama
    np.testing.assert_allclose(b[:, :3], q[:, :3], atol=1.0 * 10.0**-D + 1e-9)
    fark = (b[:, 3:] - q[:, 3:] + 180.0) % 360.0 - 180.0  # sürekli eksen 0–360 yazılabilir
    np.testing.assert_allclose(fark, 0.0, atol=TOL_ACI + 1e-9)


@pytest.mark.parametrize("kin_ad", list(GAUGELI))
@pytest.mark.parametrize("dil", ["sinumerik", "fanuc"])
def test_tcp_kapali_iki_takim_gidis_donus(dil, kin_ad):
    """Farklı boylu iki takım: okuyucu her op'ta o takımın L'siyle uç yolunu kurar."""
    kin = GAUGELI[kin_ad]()
    wcs = Wcs("G54", (12.5, -7.25, -300.0))
    ops = [_op(yarim_kure(seed=1), "C", T1), _op(yarim_kure(seed=2), "D", T2)]
    lin = [linearize(tp, kin, wcs, tp.tool.gauge_length, tol_p=1e-3, tol_a=0.05) for tp in ops]
    m = makine(dil, kin, tcp="yok")
    okunan = read_program5(post5(ops, m, _kurulum(wcs.origin), KITAPLIK), m, KITAPLIK)
    a = [x for tp in lin for x in _dunya(tp)]
    b = [x for tp in okunan for x in _dunya(tp)]
    assert [x[1] for x in b] == [x[1] for x in a]
    for i, (x, y) in enumerate(zip(a, b, strict=True)):
        assert np.linalg.norm(y[3] - x[3]) <= TOL_EKLEM, f"hareket {i} uç"
        assert aci(y[4], x[4]) <= TOL_EKSEN, f"hareket {i} eksen"


@pytest.mark.parametrize("dil", ["sinumerik", "fanuc"])
def test_tcp_kapali_is_sifiri_yorumu_yoksa_okunmaz(dil):
    """Karar: iş sıfırı programda yorumdadır; yorumlar silinirse uç yolu kurulamaz → CamError."""
    m = makine(dil, ac_masa(), tcp="yok")
    metin = post5([_op(yarim_kure(), "K", T1)], m, _kurulum((12.5, -7.25, -300.0)), KITAPLIK)
    assert "IS SIFIRI G54" in metin
    yorumsuz = "\n".join(s for s in metin.splitlines() if "IS SIFIRI" not in s) + "\n"
    with pytest.raises(CamError):
        read_program5(yorumsuz, m, KITAPLIK)


@pytest.mark.parametrize("dil", ["sinumerik", "fanuc"])
def test_tcp_kapali_takim_kitaplikta_yoksa_okunmaz(dil):
    """SPEC 51: okuyucu L'yi takım kütüphanesinden alır, yoksa CamError."""
    m = makine(dil, ac_masa(), tcp="yok")
    metin = post5([_op(yarim_kure(), "K", T1)], m, _kurulum((0.0, 0.0, 0.0)), KITAPLIK)
    with pytest.raises(CamError):
        read_program5(metin, m, ToolLibrary([T2]))


# ---------------------------------------------------------------- swivel = yok: makine koordinatı + sabit açı


def _yaysiz(tp: Toolpath) -> Toolpath:
    return replace(tp, moves=[m if m.center is None else Move(G1, m.end, feed=m.feed) for m in tp.moves])


@pytest.mark.parametrize("dil", ["sinumerik", "heidenhain", "fanuc"])
@pytest.mark.parametrize("kin_ad", ["ac_masa", "bc_masa_45"])
def test_swivel_yok_gidis_donus_yaylar_dahil(dil, kin_ad):
    """Masa-masa tezgâhta makine koordinatındaki yaylar yay kalır; okununca aynı uç, eksen, yay türü."""
    m = makine(dil, GAUGELI[kin_ad](), swivel="yok")
    ops = [_op(egik_cep(CERCEVE_1), "B", T1), _op(egik_cep(CERCEVE_2), "E", T2)]
    metin = post5(ops, m, _kurulum((12.5, -7.25, -300.0)), KITAPLIK)
    _karsilastir(ops, read_program5(metin, m, KITAPLIK), TOL_EKLEM)


@pytest.mark.parametrize("dil", ["sinumerik", "heidenhain", "fanuc"])
def test_swivel_yok_kafa_donuyorsa(dil):
    """Kafası dönen tezgâh: yaysız 3+2 yazılır ve okunur, yaylı 3+2 CamError (41 `machine_toolpath`)."""
    m = makine(dil, GAUGELI["bc_kafa_masa"](), swivel="yok")
    k = _kurulum((12.5, -7.25, -300.0))
    yayli = _op(egik_cep(CERCEVE_1), "B", T1)
    duz = _yaysiz(yayli)
    _karsilastir([duz], read_program5(post5([duz], m, k, KITAPLIK), m, KITAPLIK), TOL_EKLEM)
    with pytest.raises(CamError):
        post5([yayli], m, k, KITAPLIK)


@pytest.mark.parametrize("dil", ["haas", "grbl"])
def test_desteklenmeyen_diller(dil):
    """Karar: 5 eksen çıkışı Sinumerik, Heidenhain ve Fanuc içindir; Haas ve GRBL → CamError."""
    m = makine(dil, bc_kafa_masa(), tcp="yok", swivel="yok")
    with pytest.raises(CamError):
        post5([yarim_kure()], m, _kurulum((0.0, 0.0, 0.0)), KITAPLIK)
