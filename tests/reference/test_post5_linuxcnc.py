"""SPEC 51 K7 — LinuxCNC `rs274` çapraz kontrolü (yalnız TCP kapalı çıkış).

Testler yalnız SPEC 51 metninden, iskelet imzalarından ve main'deki SPEC 42 işlevlerinden yazıldı.
`rs274` (LinuxCNC'nin bağımsız yorumlayıcısı) programı yorumlar; kanonik `STRAIGHT_FEED` eksen değerleri
bizim eklem değerlerimizle (42 `linearize` → `joint_path`) yazılan ondalık toleransında olmalı.

G93'te LinuxCNC kanonik hızı dakika başına birim olarak kendisi hesaplar: `SET_FEED_RATE` = yazılan F × blok
boyu (2.9.9 `interp_inverse.cc`, `inverse_time_rate_straight`). Blok boyu (`interp_find.cc`,
`find_straight_length`): X, Y, Z'den biri hareket ediyorsa XYZ uzaklığı, etmiyorsa döner eksenlerin
derece cinsinden uzaklığı.
`SET_FEED_MODE` G93'te de 0'dır, 1 yalnız G95'tedir (`interp_convert.cc`): kip G93'ü ayırt etmez, bu yüzden
bütün besleme hareketleri G93 satırlarıyla bire bir eşlenir. Yazılan F'nin 42 `inverse_time` ile
karşılaştırması K6'dadır (`test_post5_g93.py`). İş sıfırı makine sıfırında (`Wcs()`): rs274'ün
sıfır ofsetleriyle program koordinatı = makine koordinatı. `rs274` PATH'te yoksa test atlanır.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import NamedTuple

import numpy as np
import pytest

from cam.model import Move, Setup, Stock, Toolpath, Wcs
from cam.multiaxis.linearize import joint_path, linearize
from cam.post import post5
from tests.cam.post5_ortak import (
    G1,
    L_TAKIM,
    RPM,
    TAKIM,
    TAKIMLAR,
    a_masa,
    ac_masa,
    makine,
    meta,
    yay_yolu,
    yon,
)
from tests.cam.test_post5_g93 import g93_tara

RS274 = shutil.which("rs274")
pytestmark = pytest.mark.skipif(
    RS274 is None, reason="LinuxCNC rs274 kurulu değil (CI kapsayıcısında çalışır; yerelde atlanır)"
)

_CANON = re.compile(r"(STRAIGHT_TRAVERSE|STRAIGHT_FEED|SET_FEED_RATE|SET_FEED_MODE)\(([^)]*)\)")
EKSEN_SIRASI = "ABC"  # rs274 STRAIGHT_FEED(x, y, z, a, b, c[, u, v, w])
TOL_L = 0.5e-3 + 1e-9  # mm, 3 ondalık
TOL_ACI = 0.5e-3 + 1e-9  # derece, 3 ondalık
# rs274 bütün sayıları "%.4f" yazar (`saicanon.cc`). Program 3 ondalıklı, iş sıfırı 0 olduğundan basılan
# konumlar tamdır; hızda yalnız basılan hızın yuvarlaması (0.5e-4 mm/dk) ve kayan nokta
# hatası (rel 1e-9) kalır.
TOL_HIZ = 0.5e-4
TOL_HIZ_REL = 1e-9
HAREKETSIZ = 1e-7  # `find_straight_length`: bundan küçük eksen farkı hareket sayılmaz
KURULUM0 = Setup("bag", Wcs("G54", (0.0, 0.0, 0.0)), Stock(-80.0, -80.0, -60.0, 80.0, 80.0, 60.0))


class Besleme(NamedTuple):
    """Bir `STRAIGHT_FEED`: başlangıç ve bitiş (x, y, z, a, b, c), etkin kanonik hız ve besleme kipi."""

    q0: np.ndarray
    q1: np.ndarray
    hiz: float | None
    kip: int


def blok_boyu(q0: np.ndarray, q1: np.ndarray) -> float:
    """LinuxCNC'nin G93 boyu: XYZ hareket ediyorsa XYZ uzaklığı [mm], yoksa döner uzaklık [derece]."""
    d = q1 - q0
    return float(np.linalg.norm(d[:3] if np.any(np.abs(d[:3]) > HAREKETSIZ) else d[3:]))


def rs274_besleme(text: str, tmp_path) -> list[Besleme]:
    """Programı rs274 ile yürütür; başlangıç bir önceki kanonik konumdur (`STRAIGHT_TRAVERSE` dahil)."""
    src = tmp_path / "prog.ngc"
    govde = [s for s in text.splitlines() if s.strip() != "%" and not re.match(r"^(N\d+\s*)?O\d", s)]
    src.write_text("%\n" + "\n".join(govde) + "\n%\n")
    tbl = tmp_path / "tool.tbl"
    tbl.write_text("".join(f"T{i} P{i} D6 Z0 ;\n" for i in range(1, 10)))
    out = subprocess.run(
        [RS274, "-t", str(tbl), str(src)],
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
    )
    sonuc = []
    feed, kip = None, 0
    konum = np.zeros(6)
    for ad, args in _CANON.findall(out.stdout):
        v = [float(a) for a in args.split(",") if a.strip()]
        if ad == "SET_FEED_RATE":
            feed = v[0]
        elif ad == "SET_FEED_MODE":
            kip = int(v[-1])
        else:
            q1 = np.array(v[:6])
            if ad == "STRAIGHT_FEED":
                sonuc.append(Besleme(konum, q1, feed, kip))
            konum = q1
    if not sonuc:
        pytest.fail(f"rs274 besleme hareketi üretmedi:\n{out.stdout[-2000:]}\n{out.stderr[-2000:]}")
    return sonuc


def rastgele_ac_yolu(seed: int = 7, n: int = 10) -> Toolpath:
    """AC masa-masada sabit tohumlu yol: küçük adımlar, eğim 20°–40°, kutuptan uzak."""
    rng = np.random.default_rng(seed)
    p = np.array([0.0, 0.0, 5.0])
    tilt, az = 30.0, 20.0
    moves = []
    for _ in range(n):
        p = p + rng.uniform(-6.0, 6.0, size=3)
        tilt = float(np.clip(tilt + rng.uniform(-5.0, 5.0), 20.0, 40.0))
        az += rng.uniform(-8.0, 8.0)
        moves.append(Move(G1, tuple(p), feed=700.0, axis=tuple(yon(tilt, az))))
    a0 = np.array(moves[0].axis)
    start = tuple(np.array([0.0, 0.0, 5.0]) + 10.0 * a0)
    moves.insert(0, Move(G1, (0.0, 0.0, 5.0), feed=300.0, axis=tuple(a0)))
    return Toolpath(name="RASTGELE", tool=TAKIM, start=start, moves=moves, rpm=RPM, meta=meta("5"))


DURUMLAR = {"k6_a_masa": (a_masa, yay_yolu), "ac_masa_rastgele": (ac_masa, rastgele_ac_yolu)}


@pytest.mark.parametrize("ad", list(DURUMLAR))
def test_k7_rs274_eklem_degerleri_ve_g93(ad, tmp_path):
    kin_f, yol_f = DURUMLAR[ad]
    kin, tp = kin_f(), yol_f()
    m = makine("fanuc", kin, tcp="yok")
    metin = post5([tp], m, KURULUM0, TAKIMLAR)

    lin = linearize(tp, kin, KURULUM0.wcs, L_TAKIM, tol_p=1e-3, tol_a=0.05)
    Q = joint_path(lin, kin, KURULUM0.wcs, L_TAKIM)
    sutun = [EKSEN_SIRASI.index(e.name) for e in kin.rotary]

    yazilan, _ = g93_tara(metin)
    assert len(yazilan) == len(lin.moves)

    besleme = rs274_besleme(metin, tmp_path)
    assert len(besleme) == len(lin.moves)  # hepsi G93 satırı: başka kipte besleme hareketi yok
    for i, (b, qb, (_, tok)) in enumerate(zip(besleme, Q[1:], yazilan, strict=True)):
        np.testing.assert_allclose(b.q1[:3], qb[:3], atol=TOL_L, err_msg=f"hareket {i} XYZ")
        np.testing.assert_allclose(b.q1[3:][sutun], qb[3:], atol=TOL_ACI, err_msg=f"hareket {i} döner")
        assert b.kip == 0, f"hareket {i}: devir başına ilerleme (G95) etkin"
        assert tok is not None and b.hiz is not None
        hiz = float(tok) * blok_boyu(b.q0, b.q1)
        assert abs(b.hiz - hiz) <= TOL_HIZ + TOL_HIZ_REL * hiz, f"hareket {i}: rs274 {b.hiz} ≠ F{tok} × boy"


def test_blok_boyu_elle():
    """3-4-5 üçgeni: XYZ hareket ederken döner eksen boya girmez; yalnız dönerken boy derecedir."""
    q0 = np.zeros(6)
    assert blok_boyu(q0, np.array([3.0, 4.0, 0.0, 30.0, 0.0, 40.0])) == pytest.approx(5.0)
    assert blok_boyu(q0, np.array([0.0, 0.0, 0.0, 30.0, 0.0, 40.0])) == pytest.approx(50.0)
