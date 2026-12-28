"""SPEC 51 — çarpışma güvenliği: geri çekme sırası, `M0` durağı, güvenli düzlem, çözüm dalı, doğrusal kurs.

Testler yalnız SPEC 51 metninden, `durum/51-5x-post.md`'deki karar listesinden, `cam/model.py`'den ve
main'deki SPEC 41 işlevlerinden yazıldı; `cam/post/multiaxis.py`, `format_multiaxis.py` ve
`read_multiaxis.py` gövdeleri okunmadı.

Kararlar (durum dosyası): geri çekme Z'si `tool_change_z`, yoksa Z kursunun üstü, ikisi de yoksa `M0`;
Heidenhain'de `L M140 MB MAX`. Yaklaşma / çıkış düzlemi ham malzemeyi ve bağlama elemanlarını takım ekseni
yönünde `CLEARANCE` aşar. Simetrik olmayan eksende bir çözüm dalı sığmazsa öbürü denenir.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import replace

import numpy as np
import pytest

from cam.model import (
    AxisLimits,
    CamError,
    Kinematics,
    Move,
    RotaryAxis,
    Setup,
    Stock,
    ToolLibrary,
    Toolpath,
    Wcs,
)
from cam.multiaxis.indexed import from_xyz, to_machine
from cam.post import post5, read_program5
from cam.setups import CLEARANCE
from tests.cam.post5_ortak import (
    DILLER,
    G1,
    RPM,
    TOL_ACI,
    TOL_P,
    ac_masa,
    aci,
    duz_yol,
    egik_cep,
    eksen,
    kesmeler,
    makine,
    meta,
    tek_yol,
    yarim_kure,
    yon,
)
from tests.cam.post_ortak import takim

T1, T2 = takim(1, L=100.0), takim(2, L=135.0, D=8.0)
KITAPLIK = ToolLibrary([T1, T2])
CERCEVE = from_xyz((10.0, -5.0, -8.0), 20.0, -15.0, 30.0)
STOK = Stock(-50.0, -50.0, -30.0, 50.0, 50.0, 0.0)
KULE = Stock(60.0, -20.0, -30.0, 80.0, 20.0, 45.0)  # ham malzemeden yüksek bağlama elemanı


_YORUM = re.compile(r"(?<!\w)\([^)]*\)|;.*$")


def _kod(satir: str) -> str:
    """Satırın yorumsuz metni; `C=DC(…)` ve `CYCLE800(…)` ayraçları yorum değildir."""
    return _YORUM.sub("", satir).upper()


def _kurulum(*fixtures, origin=(0.0, 0.0, -400.0)) -> Setup:
    return Setup("bag", Wcs("G54", origin), STOK, list(fixtures))


def _ops() -> list[Toolpath]:
    return [
        replace(duz_yol(), name="A", tool=T1),
        replace(egik_cep(CERCEVE), name="B", tool=T1),
        replace(yarim_kure(seed=1), name="C", tool=T1),
        replace(yarim_kure(seed=2), name="D", tool=T2),
        replace(egik_cep(CERCEVE), name="E", tool=T2),
        replace(duz_yol(), name="F", tool=T2),
    ]


# (dil, tcp, swivel): None → dilin varsayılanı
BICIMLER = [(d, None, None) for d in DILLER] + [("sinumerik", "yok", "yok"), ("fanuc", "yok", "yok")]
CEKME = {"tool_change_z": -3.0, "z": AxisLimits(-2000.0, 500.0)}  # Z kursu bilinen tezgâh
BICIM_ID = [f"{d}-{'tcpsiz' if t else 'tcp'}" for d, t, _ in BICIMLER]

# ---------------------------------------------------------------- program tarayıcı

_CEKME = re.compile(r"\bG53\b.*\bZ|\bSUPA\b.*\bZ|\bM140\s+MB\s+MAX")
_DURAK = re.compile(r"\bM0?0\b")
_DUZLEM = re.compile(r"\bCYCLE800\(\s*[^)\s]|\bG53\.1\b|\bPLANE\s+SPATIAL\b")  # döner eksenleri oynatır
_DONER = re.compile(r"\b[ABC]\s*=?\s*(?:DC\()?\s*[+-]?[\d.]")
_DOGRUSAL = re.compile(r"\b[XYZ]\s*=?\s*[+-]?[\d.]")
_TCP_AC = re.compile(r"\bTRAORI\b|\bFUNCTION\s+TCPM\b|\bM128\b|\bG43\.[45]\b")
_TCP_KAPAT = re.compile(r"\bTRAFOOF\b|\bFUNCTION\s+RESET\s+TCPM\b|\bM129\b|\bG49\b")
_TAKIM = re.compile(r"\bM0?6\b|\bTOOL\s+CALL\b")
_CERCEVE_SATIRI = re.compile(r"\bG68\.2\b|\bTRANS\s+DATUM\b|\bCYCLE800\b|\bPLANE\b|\bCYCL\s+DEF\b")


def _tara(metin: str) -> tuple[list[str], int, int]:
    """(ihlaller, takımsız döner konumlama sayısı, takım değişimi sayısı).

    Kural: TCP kapalıyken döner eksen konumlaması ve takım değişimi yalnız Z geri çekilmişken (ya da M0
    durağından sonra, araya doğrusal hareket girmeden) yapılır; geri çekme TCP kapalıyken yazılır.
    Kesme sırasındaki eş zamanlı hareket (G93 kipi) konumlama değildir.
    """
    ihlal, konumlama, degisim = [], 0, 0
    cekili = tcp = g93 = False
    for no, ham in enumerate(metin.splitlines(), 1):
        s = _kod(ham)
        if _TCP_KAPAT.search(s):
            tcp = False
        if re.search(r"\bG93\b", s):
            g93 = True
        if re.search(r"\bG94\b", s):
            g93 = False
        if _TAKIM.search(s):
            degisim += 1
            if not cekili and degisim > 1:
                ihlal.append(f"satır {no}: geri çekmeden takım değişimi: {ham!r}")
        if _CEKME.search(s) or _DURAK.search(s):
            if tcp:
                ihlal.append(f"satır {no}: TCP açıkken geri çekme: {ham!r}")
            cekili = True
            continue
        cerceve = _CERCEVE_SATIRI.search(s) is not None
        doner = _DUZLEM.search(s) or (not cerceve and _DONER.search(s))
        if doner and not tcp and not g93:
            konumlama += 1
            if not cekili:
                ihlal.append(f"satır {no}: geri çekmeden döner eksen hareketi: {ham!r}")
        if not cerceve and _DOGRUSAL.search(s):
            cekili = False
        if _TCP_AC.search(s):
            tcp = True
    return ihlal, konumlama, degisim


def _makine(dil, tcp, swivel, **kw):
    return makine(dil, ac_masa(), tcp=tcp, swivel=swivel, **kw)


# ---------------------------------------------------------------- geri çekme sırası


def test_tarayici_ihlali_yakaliyor():
    """Tarayıcının kendisi: çekmeden dönme, çekmeden takım değişimi ve TCP açıkken çekme bulunur."""
    iyi = "G53 G0 Z0.\nT1 M6\nG0 A10. C0.\nG0 X0. Y0. Z5.\nG53 G0 Z0.\nG0 A0. C0.\n"
    assert _tara(iyi) == ([], 2, 1)
    assert len(_tara("G53 G0 Z0.\nG0 X0. Z5.\nG0 A10. C0.\n")[0]) == 1
    assert len(_tara("T1 M6\nG0 X0. Z5.\nT2 M6\n")[0]) == 1
    assert len(_tara("G53 G0 Z0.\nG0 G43.4 X1. H1\nG53 G0 Z0.\n")[0]) == 1
    assert len(_tara('G0 X1\nCYCLE800(0,"")\n')[0]) == 1
    assert _tara("G0 X1\nCYCLE800()\n")[0] == []


@pytest.mark.parametrize("dil, tcp, swivel", BICIMLER, ids=BICIM_ID)
@pytest.mark.parametrize("cekme", [CEKME, {}], ids=["cekme_z", "m0"])
def test_doner_eksen_ve_takim_degisimi_yalniz_geri_cekilmisken(dil, tcp, swivel, cekme):
    metin = post5(_ops(), _makine(dil, tcp, swivel, **cekme), _kurulum(), KITAPLIK)
    ihlal, konumlama, degisim = _tara(metin)
    assert not ihlal, "\n".join(ihlal)
    assert degisim == 2
    assert konumlama >= 5  # altı op'ta en az beş açı değişimi (C ve D başları ayrı açıda)


def _cekme_z(metin: str) -> set[float]:
    z = set()
    for s in map(_kod, metin.splitlines()):
        if re.search(r"\b(G53|SUPA)\b", s):
            z |= {float(v) for v in re.findall(r"\bZ\s*=?\s*([+-]?[\d.]+)", s)}
    return z


@pytest.mark.parametrize("dil, tcp, swivel", [b for b in BICIMLER if b[0] != "heidenhain"])
@pytest.mark.parametrize(
    "kw, beklenen",
    [
        ({"tool_change_z": -3.0, "z": AxisLimits(-900.0, 40.0)}, -3.0),
        ({"tool_change_z": None, "z": AxisLimits(-900.0, 40.0)}, 40.0),
    ],
    ids=["tool_change_z", "kurs_ustu"],
)
def test_geri_cekme_z_degeri(dil, tcp, swivel, kw, beklenen):
    metin = post5(_ops(), _makine(dil, tcp, swivel, **kw), _kurulum(), KITAPLIK)
    assert _cekme_z(metin) == {beklenen}
    assert not any(_DURAK.search(_kod(s)) for s in metin.splitlines())


@pytest.mark.parametrize("dil, tcp, swivel", [b for b in BICIMLER if b[0] != "heidenhain"])
def test_geri_cekme_z_bilinmiyorsa_uydurulmaz_m0(dil, tcp, swivel):
    metin = post5(_ops(), _makine(dil, tcp, swivel), _kurulum(), KITAPLIK)
    assert _cekme_z(metin) == set()
    assert any(_DURAK.search(_kod(s)) for s in metin.splitlines())


def test_heidenhain_m140_ile_ceker():
    """Heidenhain'de geri çekme profil Z'sinden bağımsız `L M140 MB MAX`; durak gerekmez."""
    metin = post5(_ops(), _makine("heidenhain", None, None), _kurulum(), KITAPLIK)
    assert any(re.search(r"\bL\s+M140\s+MB\s+MAX\b", _kod(s)) for s in metin.splitlines())
    assert not any(_DURAK.search(_kod(s)) for s in metin.splitlines())


# ---------------------------------------------------------------- güvenli düzlem


def _destek(n: np.ndarray, kutular) -> float:
    """Kutuların köşelerinin `n` yönündeki en büyük izdüşümü."""
    return max(
        float(np.dot(n, k))
        for b in kutular
        for k in itertools.product((b.xmin, b.xmax), (b.ymin, b.ymax), (b.zmin, b.zmax))
    )


def _dunya_yolu(tp: Toolpath) -> list[tuple[bool, np.ndarray, np.ndarray]]:
    """Başlangıç ve bütün hareketler WCS'de: (kesme mi, uç, eksen)."""
    ilk = eksen(tp.moves[0])
    ham = [(False, np.array(tp.start), ilk)]
    ham += [(m.type != "rapid" and m in kesmeler(tp), np.array(m.end), eksen(m)) for m in tp.moves]
    if tp.frame is None:
        return ham
    return [(k, tp.frame.to_world(p), tp.frame.to_world_vec(a)) for k, p, a in ham]


@pytest.mark.parametrize("fixtures", [(), (KULE,)], ids=["stok", "yuksek_baglama"])
@pytest.mark.parametrize("dil, tcp, swivel", BICIMLER, ids=BICIM_ID)
@pytest.mark.parametrize("yol", ["3+2", "5"])
def test_yaklasma_ve_cikis_guvenli_duzlemde(yol, dil, tcp, swivel, fixtures):
    """İlk konumlama ve son nokta, takım ekseni yönünde stok + bağlamayı en az CLEARANCE aşar."""
    tp = egik_cep(CERCEVE) if yol == "3+2" else yarim_kure()
    m = _makine(dil, tcp, swivel, **CEKME)
    okunan = tek_yol(read_program5(post5([tp], m, _kurulum(*fixtures), KITAPLIK), m, KITAPLIK))
    noktalar = _dunya_yolu(okunan)
    kesme = [i for i, (k, _, _) in enumerate(noktalar) if k]
    assert kesme[0] >= 1 and kesme[-1] < len(noktalar) - 1, "yaklaşma / çıkış hareketi yok"
    # takım boyu ve dönme kolu üzerinden açı yuvarlaması (TCP kapalı) + ondalık
    tol = TOL_P + 2.0 * np.radians(TOL_ACI) * 1000.0
    for ad, grup in (("yaklaşma", noktalar[: kesme[0]]), ("çıkış", noktalar[kesme[-1] + 1 :])):
        en_yuksek = max(float(p @ a) - _destek(a, (STOK, *fixtures)) for _, p, a in grup)
        assert en_yuksek >= CLEARANCE - tol, ad


# ---------------------------------------------------------------- çözüm dalı seçimi


def _ac(a_min: float, a_max: float) -> Kinematics:
    a, c = ac_masa().rotary
    return Kinematics(rotary=(RotaryAxis("A", "masa", a.u, a.pivot, a_min, a_max), c))


def _egilen_yol() -> Toolpath:
    """Eksen kutba yakın (3°) başlar, 45°'ye eğilir; azimut sabit 90°. AC masada A = ±eğim, iki dal."""
    egim = np.linspace(3.0, 45.0, 15)
    moves = [Move(G1, (2.0 * i, 0.0, 0.0), feed=600.0, axis=tuple(yon(t, 90.0))) for i, t in enumerate(egim)]
    start = tuple(np.array(moves[0].end) + 10.0 * np.array(moves[0].axis))
    return Toolpath(name="DAL", tool=T1, start=start, moves=moves, rpm=RPM, meta=meta("5"))


@pytest.mark.parametrize(
    "dil, tcp",
    [("sinumerik", None), ("heidenhain", None), ("fanuc", None), ("sinumerik", "yok"), ("fanuc", "yok")],
)
@pytest.mark.parametrize("sinir", [(-10.0, 60.0), (-60.0, 10.0)], ids=["arti_dal", "eksi_dal"])
def test_simetrik_olmayan_sinirda_sigan_dal_secilir(dil, tcp, sinir):
    """Başlangıç iki dalda da sınır içinde (±3°), yol yalnız birinde: hangi yan olursa olsun yazılır."""
    tp = _egilen_yol()
    m = makine(dil, _ac(*sinir), tcp=tcp, **CEKME)
    okunan = kesmeler(tek_yol(read_program5(post5([tp], m, _kurulum(), KITAPLIK), m, KITAPLIK)))
    son = okunan[-1]
    assert aci(son.axis, tp.moves[-1].axis) <= 2.0 * TOL_ACI + 1e-9
    assert np.linalg.norm(np.subtract(son.end, tp.moves[-1].end)) <= 0.05


@pytest.mark.parametrize("dil, tcp", [("sinumerik", None), ("heidenhain", None), ("fanuc", "yok")])
def test_hicbir_dal_sigmazsa_hata(dil, tcp):
    m = makine(dil, _ac(-10.0, 10.0), tcp=tcp, **CEKME)
    with pytest.raises(CamError):
        post5([_egilen_yol()], m, _kurulum(), KITAPLIK)


# ---------------------------------------------------------------- doğrusal kurs

GENIS = 5000.0


@pytest.mark.parametrize("i, ad", list(enumerate("xyz")))
@pytest.mark.parametrize("dil, tcp, swivel", BICIMLER, ids=BICIM_ID)
@pytest.mark.parametrize("yol", ["3+2", "5"])
def test_dogrusal_kurs_eklem_degerleriyle_denetlenir(yol, dil, tcp, swivel, i, ad):
    """Dönen masada doğrusal eksen değeri uç koordinatı değildir: sınır 41 `to_machine` değerlerine uygulanır.

    Döner eksen sınırları tek dal bırakır; geniş kursta yazılır, üst sınır en büyük eklem
    değerinin 1 mm altındaysa CamError."""
    tp = egik_cep(CERCEVE) if yol == "3+2" else yarim_kure()
    setup = _kurulum()
    q = to_machine(tp, ac_masa(), setup.wcs, 100.0)
    a, c = ac_masa().rotary
    dar = [(float(q[:, k].min()) - 5.0, float(q[:, k].max()) + 5.0) for k in (3, 4)]
    kin = Kinematics(
        rotary=(
            RotaryAxis("A", "masa", a.u, a.pivot, min(dar[0][0], -1.0), max(dar[0][1], 1.0)),
            RotaryAxis("C", "masa", c.u, c.pivot, min(dar[1][0], -1.0), max(dar[1][1], 1.0)),
        )
    )
    np.testing.assert_allclose(to_machine(tp, kin, setup.wcs, 100.0), q, atol=1e-9)

    def m(ust: float):
        kw = {"z": AxisLimits(-GENIS, GENIS), "tool_change_z": -GENIS + 1.0, ad: AxisLimits(-GENIS, ust)}
        return makine(dil, kin, tcp=tcp, swivel=swivel, **kw)

    assert post5([tp], m(GENIS), setup, KITAPLIK)
    with pytest.raises(CamError) as e:
        post5([tp], m(float(q[:, i].max()) - 1.0), setup, KITAPLIK)
    assert re.search(rf"\b{ad}\b", str(e.value), re.I), str(e.value)
