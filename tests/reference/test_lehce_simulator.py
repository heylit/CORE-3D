"""Haas, GRBL, Sinumerik ve Heidenhain freze çıktısı ↔ projeden bağımsız yürütücüler.

GRBL: GRBL 1.1h yazılımının kendisi (`grbl_iz`) + aynı float32 yay hesabı (araçsız ortamlar için).
Haas: LinuxCNC `rs274`. Sinumerik: PyPI `nc-gcode-interpreter`. Araç yoksa ilgili test atlanır.
Heidenhain: serbest araç yok; kılavuz kurallarından yazılmış `HeidenhainRef`.
Simülatör sonucu tezgâh doğrulaması değildir (profiller `verified: false` kalır).
"""

from __future__ import annotations

import importlib.util
import re
from dataclasses import replace

import numpy as np
import pytest

from cam.gcode import GRBL, write
from cam.model import CamError, Move, MoveType, Toolpath
from cam.post import builtin_machines, post
from tests.cam.post_ortak import iki_takim, ortala, sinirla, takim
from tests.reference.gcode_check import compare, expected
from tests.reference.lehce_ref import (
    GRBL_IZ,
    HeidenhainRef,
    cokcizgi_farki,
    grbl_yaylari,
    grbl_yazilimi,
    sinumerik_yurut,
)
from tests.reference.test_gcode_crosscheck import RS274, _random_job, retracted_job, rs274_moves

G0, G1, G2, G3 = MoveType.RAPID, MoveType.LINEAR, MoveType.ARC_CW, MoveType.ARC_CCW
IS = {"kontur-cep-delik": retracted_job} | {
    f"rastgele{s}": (lambda s=s: _random_job(s)) for s in (1, 2, 3, 4, 5, 20261018)
}
isler = pytest.mark.parametrize("is_ad", list(IS))
grbl_gerek = pytest.mark.skipif(GRBL_IZ is None, reason="grbl_iz yok (scripts/grbl_iz_kur.sh)")


def makine(ad: str):
    """Örnek profil, eksen kursu olmadan: burada dil sınanıyor, kurs değil."""
    return replace(builtin_machines()[ad], x=None, y=None, z=None, tool_change_z=None)


def hazirla(ops, m):
    out = []
    for op in ops:
        t = op.tool
        op = replace(op, tool=replace(takim(t.id, L=100.0, D=t.D, name=t.name), kind=t.kind))
        out.append(sinirla(op, m))
    return out


def tam_daireler(n: int = 60) -> list[Toolpath]:
    """Küçük yarıçaplı düz ve helis tam daireler (helisle dalış, delik frezeleme), 0–300 mm konumda."""
    rng = np.random.default_rng(7)
    ops = []
    for k in range(n):
        x, y = rng.uniform(0, 300, 2).round(3)
        r, a = rng.uniform(0.5, 4.0), rng.uniform(0, 2 * np.pi)
        c = (float(x + r * np.cos(a)), float(y + r * np.sin(a)))
        t = G3 if k % 2 else G2
        moves = [
            Move(G1, (x, y, -1.0), 200.0),
            Move(t, (x, y, -1.5), 300.0, center=c),  # helis turu
            Move(t, (x, y, -1.5), 300.0, center=c),  # düz tur
            Move(G0, (x, y, 5.0)),
        ]
        ops.append(Toolpath(f"daire{k}", takim(1), (x, y, 5.0), moves, rpm=8000.0))
    return ops


# ------------------------------------------------------------------ GRBL


def _grbl_metni(yazici: str, ops) -> str:
    return write(ops, GRBL) if yazici == "write" else post(ops, makine("ORNEK-GRBL-ROUTER"))


@pytest.mark.parametrize("yazici", ["write", "post"])
def test_grbl_tam_daire_kesiliyor(yazici):
    """GRBL 1.1 (gcode.c 682–683): düzlemde eksen kelimesi olmayan yay hata 26 / 32 verir.
    mc_arc açıyı float32 ile hesaplar: bitişi başlangıcına eşit yayı yuvarlama yüzünden sıfır açı sayıp
    sessizce atlayabilir (helis turu o zaman dik dalıştır). Her daire toplam 2π süpürmeli."""
    ops = tam_daireler()
    yaylar = grbl_yaylari(_grbl_metni(yazici, ops))
    eksensiz = [n for n, eksen, *_ in yaylar if not eksen]
    assert not eksensiz, f"X/Y'siz yay satırları (GRBL reddeder): {eksensiz[:5]}"
    toplam = sum(abs(a) for _, _, a, _, _ in yaylar)
    assert toplam == pytest.approx(2 * len(ops) * 2 * np.pi, rel=1e-3)


@grbl_gerek
@pytest.mark.parametrize("yazici", ["write", "post"])
@pytest.mark.parametrize("is_ad", [*IS, "tam-daireler"])
def test_grbl_yazilimi_modelle_ayni(is_ad, yazici, tmp_path):
    """GRBL'in kendi yazılımı programı hatasız kabul eder ve modeldeki yolu keser."""
    ops = hazirla(tam_daireler() if is_ad == "tam-daireler" else IS[is_ad](), makine("ORNEK-GRBL-ROUTER"))
    adimlar, hatalar = grbl_yazilimi(_grbl_metni(yazici, ops), tmp_path)
    assert not hatalar, hatalar[:5]
    errs = cokcizgi_farki(expected(ops, GRBL.peck_clearance), adimlar)
    assert not errs, "\n".join(errs[:10])


def test_grbl_farkli_boylu_takimlar_telafisiz_yazilmaz():
    """GRBL'de takım tablosu yok: 15 mm uzun ikinci takım telafisiz 15 mm derine iner → CamError."""
    m = builtin_machines()["ORNEK-GRBL-ROUTER"]
    ops = iki_takim(takim(1, L=60.0), takim(2, L=75.0))
    with pytest.raises(CamError, match="boy"):
        post(ops, m, ortala(m, ops, 75.0, z_ek=10.0))


def test_grbl_takim_boyu_farki_yaziliyor():
    """SPEC 30: `post`, `length_offsets`'i olduğu gibi geçirir; her takımdan sonra G43.1 Z<ΔL>."""
    m = builtin_machines()["ORNEK-GRBL-ROUTER"]
    ops = iki_takim(takim(1, L=60.0), takim(2, L=75.0))
    text = post(ops, m, ortala(m, ops, 75.0, z_ek=10.0), length_offsets={1: 0.0, 2: 15.0})
    assert re.findall(r"^(?:T(\d)(?: M0)?|G43\.1 Z([\d.]+))$", text, re.M) == [
        ("1", ""),
        ("", "0."),
        ("2", ""),
        ("", "15."),
    ]


@grbl_gerek
def test_grbl_yazilimi_uzun_takimi_yukari_kaydiriyor(tmp_path):
    """GRBL yazılımı G43.1 Z15 ile ikinci takımın bütün Z'lerini 15 mm yukarı alır (referans takıma göre)."""
    m = builtin_machines()["ORNEK-GRBL-ROUTER"]
    ops = iki_takim(takim(1, L=60.0), takim(2, L=75.0))
    text = post(ops, m, ortala(m, ops, 75.0, z_ek=10.0), length_offsets={1: 0.0, 2: 15.0})
    adimlar, hatalar = grbl_yazilimi(text, tmp_path)
    assert not hatalar
    dip = {S: min(a.p[2] for a in adimlar if not a.rapid and a.S == S) for S in (10000.0, 8000.0)}
    assert dip == pytest.approx({10000.0: -1.0, 8000.0: -2.0 + 15.0}, abs=1e-4)


# ------------------------------------------------------------------ Haas


@pytest.mark.skipif(RS274 is None, reason="LinuxCNC rs274 kurulu değil")
@isler
def test_haas_rs274_modelle_ayni(is_ad, tmp_path, monkeypatch):
    """LinuxCNC G83'ü 0.254 mm payla açar; Haas'ta pay Setting 22'dir (tezgâhta doğrulanmalı).
    LinuxCNC son gagadan sonra R'de durmadan başlangıç Z'sine çıkar: hızlı bitişleri karşılaştırılmaz."""
    monkeypatch.setenv("HOME", str(tmp_path))  # rs274 $HOME/.tool.mmap paylaşır: paralel koşuda çöker
    m = makine("ORNEK-HAAS-DIK")
    ops = hazirla(IS[is_ad](), m)
    errs = compare(expected(ops, 0.254), rs274_moves(post(ops, m), tmp_path))
    errs = [e for e in errs if not re.search("takım|devir|hızlı", e)]
    assert not errs, "\n".join(errs[:10])


# ------------------------------------------------------------------ Sinumerik


@pytest.mark.skipif(
    importlib.util.find_spec("nc_gcode_interpreter") is None, reason="nc-gcode-interpreter kurulu değil"
)
@pytest.mark.parametrize("is_ad", [*IS, "tam-daireler"])
def test_sinumerik_yorumlayicisi_modelle_ayni(is_ad):
    m = makine("ORNEK-SINUMERIK-DIK")
    ops = hazirla(tam_daireler() if is_ad == "tam-daireler" else IS[is_ad](), m)
    errs = cokcizgi_farki(expected(ops, 0.5), sinumerik_yurut(post(ops, m)))
    assert not errs, "\n".join(errs[:10])


# ------------------------------------------------------------------ Heidenhain


@pytest.mark.parametrize("is_ad", [*IS, "tam-daireler"])
def test_heidenhain_yolu_modelle_ayni(is_ad):
    m = makine("ORNEK-HEIDENHAIN-DIK")
    ops = hazirla(tam_daireler() if is_ad == "tam-daireler" else IS[is_ad](), m)
    act = HeidenhainRef().run(post(ops, m))
    # CP bitişi yazılmaz, açıyla hesaplanır: sonraki başlangıç ve merkez 3 ondalıktan biraz sapabilir
    errs = [e for e in compare(expected(ops, 0.5), act) if "başlangıç" not in e and "merkez" not in e]
    assert not errs, "\n".join(errs[:10])


def test_heidenhain_247_devam_satiri():
    """`~` satır sonunda, `Q339` sonraki numarasız satırda (kaynaklar: `HeidenhainRef`)."""
    m = makine("ORNEK-HEIDENHAIN-DIK")
    ref = HeidenhainRef()
    ref.run(post(hazirla(retracted_job(), m), m))
    assert ref.preset == 1
