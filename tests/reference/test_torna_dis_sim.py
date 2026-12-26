"""
Diş açmanın bağımsız simülatörle doğrulanması (LinuxCNC `rs274`, G32 → G33).

Diş, çoğu parçada ham çapta değil, önceden tornalanmış daha küçük çaptadır (x0 < D/2; içte x0 > d/2).
Beklenen form ISO 68-1 / uç geometrisinden: r burunlu 60° uç, temas derinliği h; x0 yarıçapındaki
diş boşluğu genişliği b = 2·[(h − r)·tan 30° + r / cos 30°], adım P.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from cam.lathe_ops import TurnCut, iso_thread_depth, thread, turn
from cam.model import CylinderStock
from tests.reference.test_torna_sim import KABA, TAKIM, _esles, kesit, rs274, yurut

P = 1.5
X0 = 12.0  # mm, dişin açıldığı yarıçap (dışta büyük, içte küçük çap / 2)
Z_BAS, Z_SON = 5.0, -14.0
H_DIS = 0.02
DEVIR = TurnCut(feed=P, rpm=800)


def _bosluklar(k, x: float, z0: float, z1: float) -> tuple[np.ndarray, np.ndarray]:
    """x yarıçapında, [z0, z1] içinde tam kalan boşlukların (merkez, genişlik) dizileri."""
    j = int(np.searchsorted(k.x, x))
    ic = (k.z > z0) & (k.z < z1)
    bos, z = ~k.dolu[ic, j], k.z[ic]
    d = np.flatnonzero(np.diff(bos.astype(int)))
    a = [i for i in d if not bos[i]]
    b = [i for i in d if bos[i]]
    b = [i for i in b if i > a[0]]
    cift = list(zip(a, b, strict=False))
    return (
        np.array([(z[i] + z[j]) / 2 + k.h / 2 for i, j in cift]),
        np.array([(j - i) * k.h for i, j in cift]),
    )


@rs274
@pytest.mark.parametrize("infeed", ["radyal", "yanak"])
@pytest.mark.parametrize("side", ["dis", "ic"])
@pytest.mark.parametrize("fark", [0.0, 4.0], ids=["ham-capta", "tornalanmis-capta"])
def test_dis(fark, side, infeed, tmp_path):
    """Aynı programda boy tornalama (fark > 0) ve diş: çarpma yok, adım, dip ve boşluk genişliği doğru."""
    if side == "dis":
        ham, takim, kaba_t = CylinderStock(D=2 * (X0 + fark), zmin=-30, zmax=0), TAKIM[31], TAKIM[21]
    else:
        ham, takim, kaba_t = CylinderStock(D=40, zmin=-30, zmax=0, d=2 * (X0 - fark)), TAKIM[32], TAKIM[24]
    ops = [turn(ham, kaba_t, KABA, X0, -20, side=side)] if fark else []
    h = iso_thread_depth(P, external=side == "dis")
    ops.append(thread(ham, takim, DEVIR, Z_BAS, Z_SON, X0, P, h, 0.3, 0.05, 1, infeed, side))
    s = yurut(ops, ham, tmp_path, kesit(ham, H_DIS))
    _esles(ops, s.hareketler)
    assert not s.carpma, s.carpma[:5]
    assert not s.durum, s.durum[:5]

    k, r = s.kesit, takim.nose_r
    yon = -1 if side == "dis" else 1  # dişin dibi: dışta eksene, içte dışarı doğru
    merkez, b = _bosluklar(k, X0 + yon * 1.5 * H_DIS, -12, -1)
    assert len(merkez) >= 6
    assert np.allclose(np.diff(merkez), P, atol=2 * H_DIS)
    beklenen = 2 * ((h - r) * math.tan(math.pi / 6) + r / math.cos(math.pi / 6))
    assert np.allclose(b, beklenen, atol=4 * H_DIS)
    dibe_yakin = int(np.searchsorted(k.x, X0 + yon * (h - 2 * H_DIS)))
    assert not k.dolu[np.searchsorted(k.z, merkez), dibe_yakin].any()
    dip = int(np.searchsorted(k.x, X0 + yon * (h + 2 * H_DIS)))
    assert k.dolu[(k.z > -12) & (k.z < -1), dip].all()
