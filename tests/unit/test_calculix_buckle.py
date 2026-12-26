"""
SPEC 68a — `fileio.calculix.to_inp_buckle(model, n_modes=4) -> str` (*BUCKLE adımı).

SPEC metni imza vermez; sözleşme kodu yazan oturumun bildirdiğidir (gövde okunmadı):
to_inp ile aynı ağ ve malzeme; mesnetler (*BOUNDARY) *STEP'ten önce; adım *STEP, *BUCKLE, mod sayısı,
*CLOAD referans yük, *END STEP. ModelError: yük yok, sıfırdan farklı BC değeri, n_modes < 1 ya da tamsayı
değil.
Kaynak: CalculiX CrunchiX User's Manual 2.21, *BUCKLE, *BOUNDARY, *CLOAD.
"""

from __future__ import annotations

import subprocess
from collections import defaultdict

import numpy as np
import pytest

from core.burkulma import buckling
from core.elements import tet10
from core.model import BC, DOF_NAMES, ModelError
from fileio import calculix
from tests.reference.calculix import CCX
from tests.reference.test_ccx_buckle import burkulma_carpanlari, konsol

AG_BLOKLARI = ("*NODE", "*ELEMENT", "*ELSET", "*MATERIAL", "*ELASTIC", "*SOLID SECTION")


def to_inp_buckle(*args, **kw) -> str:
    """Ürün işlevi; henüz yoksa "uygulanmamış" (kök conftest.py kuralı)."""
    if not hasattr(calculix, "to_inp_buckle"):
        raise NotImplementedError("SPEC 68a: fileio.calculix.to_inp_buckle henüz yok")
    return calculix.to_inp_buckle(*args, **kw)


def bloklar(inp: str) -> list[tuple[str, list[str]]]:
    """Girdi metni → [(anahtar satırı, veri satırları)]; anahtar büyük harf ve boşluksuz virgüllü."""
    sonuc: list[tuple[str, list[str]]] = []
    for satir in inp.splitlines():
        s = satir.strip()
        if not s or s.startswith("**"):
            continue
        if s.startswith("*"):
            sonuc.append((",".join(p.strip() for p in s.upper().split(",")), []))
        else:
            sonuc[-1][1].append(s)
    return sonuc


def anahtarlar(inp: str) -> list[str]:
    return [a.split(",")[0] for a, _ in bloklar(inp)]


def ag(inp: str) -> list[tuple[str, list[str]]]:
    return [b for b in bloklar(inp) if b[0].split(",")[0] in AG_BLOKLARI]


def veri(inp: str, anahtar: str) -> list[list[str]]:
    return [
        [p.strip() for p in s.split(",")]
        for a, satirlar in bloklar(inp)
        if a.split(",")[0] == anahtar
        for s in satirlar
    ]


# --- metin yapısı --------------------------------------------------------------------------


def test_adim_sirasi():
    """Tek adım: *BOUNDARY < *STEP < *BUCKLE < *CLOAD < *END STEP; statik adım yok."""
    a = anahtarlar(to_inp_buckle(konsol(1)))
    for ad in ("*STEP", "*BUCKLE", "*END STEP"):
        assert a.count(ad) == 1, ad
    assert "*STATIC" not in a
    son_mesnet = max(i for i, ad in enumerate(a) if ad == "*BOUNDARY")
    assert son_mesnet < a.index("*STEP")
    assert a.index("*BUCKLE") == a.index("*STEP") + 1
    assert a.index("*BUCKLE") < a.index("*CLOAD") < a.index("*END STEP")
    assert a[-1] == "*END STEP"


@pytest.mark.parametrize("kw, beklenen", [({}, 4), ({"n_modes": 7}, 7)], ids=["varsayilan", "7"])
def test_mod_sayisi(kw, beklenen):
    """*BUCKLE'ın ilk veri alanı istenen çarpan sayısıdır; varsayılan 4."""
    assert int(veri(to_inp_buckle(konsol(1), **kw), "*BUCKLE")[0][0]) == beklenen


def test_ag_ve_malzeme_to_inp_ile_ayni():
    m = konsol(1)
    beklenen = ag(calculix.to_inp(m))
    assert any("C3D10" in a for a, _ in beklenen)
    assert ag(to_inp_buckle(m)) == beklenen


def test_mesnetler():
    """*BOUNDARY satırları (düğüm, ilk DOF, son DOF[, değer]) modelin BC'lerini tam karşılar, değer 0."""
    m = konsol(1)
    tutulu = set()
    for s in veri(to_inp_buckle(m), "*BOUNDARY"):
        ilk = int(s[1])
        son = int(s[2]) if len(s) > 2 and s[2] else ilk
        tutulu |= {(int(s[0]), k) for k in range(ilk, son + 1)}
        assert len(s) < 4 or float(s[3]) == 0.0
    assert tutulu == {(bc.node, DOF_NAMES[bc.dof] + 1) for bc in m.bcs}


def test_referans_yuk():
    """*CLOAD = model.loads (düğüm ve DOF başına toplam)."""
    m = konsol(1)
    yazilan: dict = defaultdict(float)
    for dugum, dof, deger in veri(to_inp_buckle(m), "*CLOAD"):
        yazilan[int(dugum), int(dof)] += float(deger)
    beklenen: dict = defaultdict(float)
    for ld in m.loads:
        beklenen[ld.node, DOF_NAMES[ld.dof] + 1] += ld.value
    assert dict(yazilan) == pytest.approx(dict(beklenen), rel=1e-11)


def test_model_degismez():
    m = konsol(1)
    once = m.to_dict()
    to_inp_buckle(m)
    assert m.to_dict() == once


# --- hatalar ---------------------------------------------------------------------------------


def test_hata_yuk_yok():
    m = konsol(1)
    m.loads = []
    with pytest.raises(ModelError):
        to_inp_buckle(m)


def test_hata_sifirdan_farkli_mesnet():
    m = konsol(1)
    m.bcs[0] = BC(m.bcs[0].node, m.bcs[0].dof, 0.01)
    with pytest.raises(ModelError):
        to_inp_buckle(m)


@pytest.mark.parametrize("n_modes", [0, -1, 2.5, "4", None])
def test_hata_gecersiz_mod_sayisi(n_modes):
    with pytest.raises(ModelError):
        to_inp_buckle(konsol(1), n_modes)


# --- K7: ccx ürün yazıcısının dosyasını çözer ----------------------------------------------------


def ccx_calistir(inp: str, workdir) -> np.ndarray:
    (workdir / "model.inp").write_text(inp)
    p = subprocess.run(
        [CCX, "-i", "model"],
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
    )
    dat = workdir / "model.dat"
    if p.returncode != 0 or not dat.exists() or "*error" in p.stdout.lower():
        raise RuntimeError(f"ccx başarısız (kod {p.returncode}):\n{p.stdout[-3000:]}\n{p.stderr[-2000:]}")
    return burkulma_carpanlari(dat.read_text())


@pytest.mark.skipif(CCX is None, reason="CalculiX (ccx) kurulu değil")
def test_ccx_carpanlari_buckling_ile_ayni(tmp_path):
    """K7 konsolu (k = 2): ccx'in ilk 4 çarpanı core.burkulma.buckling ile göreli 1e-4 içinde eşit."""
    m = konsol(2)
    inp = to_inp_buckle(m, 4)
    if not hasattr(tet10, "kg"):
        raise NotImplementedError("SPEC 68a aşama 2: tet10.kg henüz yok")
    lam = ccx_calistir(inp, tmp_path)
    assert lam.shape == (4,)
    np.testing.assert_allclose(buckling(m, 4).lam, lam, rtol=1e-4)
