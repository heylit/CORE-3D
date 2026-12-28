"""SPEC 03 — ince hilal bölgenin iç ofseti (cam/offset.py).

Testler SPEC 03 metninden ve kapalı form geometriden yazıldı; `cam/offset.py` okunmadı.

Hilal: a yarıçaplı daire (merkez 0) eksi b yarıçaplı daire (merkez (e, 0)); en kalın yeri a + e − b.
İç ofset (Ω ⊖ B_d) yine hilaldir: a → a − d, b → b + d. Alanı π·a² − kesişim(a, b, e); iki dairenin kesişim
alanı standart mercek formülüdür. d* = (a + e − b)/2'de boşalır. d* çevresinde yayların yalnız orta noktası
sınırdadır; ofset burada da hata vermemeli.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from cam import ops2d
from cam.features import FaceFeature, Features, OpenFeature
from cam.model import Stock
from cam.offset import offset
from cam.ops2d import Cut
from cam.plan import plan_mill_features
from cam.profile import Arc, Profile, Region
from tests.cam.plan_ek_a import MALZEME, freze_lib

# Dışbükey köşesi w = 5, 3, 1.5 mm içeride olan adanın köşesinde takımın bıraktığı hilaller (e = w·√2) ve
# daha kalın / daha yassı örnekler.
HILALLER = [
    (1.0, 8.0, 5 * math.sqrt(2)),
    (1.0, 5.0, 3 * math.sqrt(2)),
    (1.0, 3.0, 1.5 * math.sqrt(2)),
    (3.0, 8.0, 5.5),
    (5.0, 8.0, 4.0),
    (10.0, 9.5, 0.6),
    (1.0, 20.0, 19.1),
]


def hilal(a: float, b: float, e: float) -> Region:
    x = (a * a - b * b + e * e) / (2 * e)  # iki dairenin kesişim doğrusu
    y = math.sqrt(a * a - x * x)
    return Region(Profile([Arc((x, y), (x, -y), (0.0, 0.0), True), Arc((x, -y), (x, y), (e, 0.0), False)]))


def hilal_alani(a: float, b: float, e: float) -> float:
    if b >= a + e:
        return 0.0
    kesisim = (
        a * a * math.acos((e * e + a * a - b * b) / (2 * e * a))
        + b * b * math.acos((e * e + b * b - a * a) / (2 * e * b))
        - 0.5 * math.sqrt((-e + a + b) * (e + a - b) * (e - a + b) * (e + a + b))
    )
    return math.pi * a * a - kesisim


def alan(bolgeler: list[Region]) -> float:
    return sum(r.area for r in bolgeler)


@pytest.mark.parametrize("a, b, e", HILALLER)
def test_hilal_ofset_alani(a, b, e):
    bolge, d_son = hilal(a, b, e), (a + e - b) / 2
    assert bolge.area == pytest.approx(hilal_alani(a, b, e), rel=1e-6)
    for d in np.linspace(0.05, 0.95, 10) * d_son:
        A = hilal_alani(a - d, b + d, e)
        assert alan(offset(bolge, float(d))) == pytest.approx(A, rel=1e-6, abs=1e-9)
    for d in (1.01 * d_son, 1.5 * d_son):
        assert offset(bolge, float(d)) == []


@pytest.mark.parametrize("a, b, e", HILALLER)
def test_hilal_ofset_bosalma_sinirinda_hata_vermez(a, b, e):
    """d = d*·(1 ± ε), ε = 1e-12 … 1e-3: CamError yok, alan sıfıra yakın (alan ~ (d* − d)^1.5)."""
    bolge, d_son = hilal(a, b, e), (a + e - b) / 2
    eps = np.logspace(-12, -3, 37)
    for d in np.concatenate([d_son * (1 - eps), [d_son], d_son * (1 + eps)]):
        A = hilal_alani(a - d, b + d, e)
        assert alan(offset(bolge, float(d))) == pytest.approx(A, abs=1e-5)


def test_hilal_birakan_cep_ve_plan():
    """100×60 zarf, ada soldan / önden / arkadan 5 mm içeride: Ø16 köşede ince hilale girer."""
    E = Profile.rectangle(0, 0, 100, 60)
    ada = Profile.rectangle(5, 5, 95, 50)
    omega = Region(offset(Region(E), -9.0)[0].outer, holes=[ada])
    T1 = freze_lib().get(1)
    cut = Cut(20.0, 15.0, 4.0, 1000.0, 300.0, 5000.0, 40.0, stepover=6.0)
    ops2d.pocket(omega, T1, cut).validate()

    f = Features(
        faces=(FaceFeature(z=20.0, depth=2.0, boundary=E),),
        pockets=(),
        opens=(OpenFeature(E, (ada,), 20.0, 15.0),),
        holes=(),
    )
    p = plan_mill_features(f, 0.0, Stock(-2, -2, 0, 102, 62, 22), freze_lib(), MALZEME)
    assert "opens[0]" in {o.feature for o in p.ops}
