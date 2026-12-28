"""SPEC AT8 K1–K4 — bilinmeyeni olmayan (tamamen sabit) eskizde çözücü SVD'ye girmez.

Testler yalnızca specs AT8 metninden ("Kapsam", "Kabul kriterleri") ve sketch/model.py, sketch/solver.py
genel arayüzünden (solve, dof, SolveResult, SketchError) yazıldı. Beklenen değerler elle hesaplandı:
merkez c = (0, 0), a = (10, 0) → |ca| = 10; b = (0, 10) → |cb| = 10 (tutarlı); b = (0, 11) → |cb| = 11,
artık | |cb| − |ca| | = 1,0 mm.

Bugünkü durumda (CORE-3D main 933c397) K1 `IndexError` ile düşüyor; K2 hata veriyor ama metin yayı
adlandırmıyor. Bunlar `xfail(strict=True)` ile işaretli; kod düzelince kodlayıcı değil test oturumu işareti
kaldırır. K3 ve K4 bugün geçen korumalardır.
"""

from __future__ import annotations

import re

import numpy as np
import pytest

from sketch.model import Arc, Constraint, ConstraintType, Line, Point, Sketch, SketchError
from sketch.solver import SolveResult, dof, solve

CT = ConstraintType
TOL_X = 1e-12  # mm; sabit noktalar hiç oynamamalı
TOL_ARTIK = 1e-9  # mm; SPEC K2 ±1e-9

K1_XFAIL = pytest.mark.xfail(
    strict=True, raises=IndexError, reason="SPEC AT8 K1: bilinmeyensiz eskizde SVD boş dizide IndexError"
)
K2_XFAIL = pytest.mark.xfail(strict=True, reason="SPEC AT8 K2: hata metni tutmayan yayı adlandırmıyor")


# --- Yardımcılar --------------------------------------------------------------------------------------


def sabit_yay(b: tuple[float, float] = (0.0, 10.0), **ek_ogeler) -> Sketch:
    """Merkez c = (0,0), başlangıç a = (10,0), bitiş b; üç nokta da sabit. Yay CCW a → b."""
    return Sketch(
        points={
            "c": Point(0.0, 0.0, True),
            "a": Point(10.0, 0.0, True),
            "b": Point(b[0], b[1], True),
        },
        entities={"y": Arc("c", "a", "b"), **ek_ogeler},
    )


def konumlar(s: Sketch) -> dict[str, tuple[float, float]]:
    return {k: (p.x, p.y) for k, p in s.points.items()}


def sayilar(metin: str) -> list[float]:
    """Metindeki ondalık sayılar; Türkçe virgül ("1,0") ve nokta ("1.0") ikisi de kabul."""
    return [float(t.replace(",", ".")) for t in re.findall(r"\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?", metin)]


def noktalar_degismedi(res: SolveResult, s: Sketch) -> None:
    assert set(res.points) == set(s.points)
    for k, p in s.points.items():
        np.testing.assert_allclose(res.points[k], [p.x, p.y], rtol=0, atol=TOL_X)


# --- K1: tutarlı sabit yay → başarılı, DOF = 0, noktalar değişmez ------------------------------------


@K1_XFAIL
def test_k1_sabit_yay_cozulur():
    s = sabit_yay()
    res = solve(s)
    assert isinstance(res, SolveResult)
    assert res.dof == 0
    assert res.residual <= 1e-10
    noktalar_degismedi(res, s)


@K1_XFAIL
def test_k1_girdi_eskiz_degismez():
    s = sabit_yay()
    once = konumlar(s)
    solve(s)
    assert konumlar(s) == once


@K1_XFAIL
def test_k1_sabit_yay_ve_sabit_cizgi():
    """Kapsam 2: bilinmeyen yok, birden çok öğe; yay koşulu tutuyor → başarılı."""
    s = sabit_yay(l=Line("c", "a"))
    res = solve(s)
    assert res.dof == 0
    noktalar_degismedi(res, s)


@K1_XFAIL
def test_k1_tutan_sabit_kisitla():
    """Kapsam 2: bilinmeyen yok, kısıt artığı 0 (|ca| = 10) → başarılı."""
    s = sabit_yay()
    s.constraints.append(Constraint(CT.DISTANCE, ("c", "a"), 10.0))
    res = solve(s)
    assert res.dof == 0
    noktalar_degismedi(res, s)


def test_k1_dof_fonksiyonu_sifir():
    """dof() bugün de 0 döndürüyor; koruma."""
    assert dof(sabit_yay()) == 0


# --- K2: tutarsız sabit yay → SketchError, metinde artık 1,0 -----------------------------------------


def test_k2_tutarsiz_sabit_yay_sketcherror():
    with pytest.raises(SketchError):
        solve(sabit_yay(b=(0.0, 11.0)))


def test_k2_metinde_artik_bir():
    with pytest.raises(SketchError) as e:
        solve(sabit_yay(b=(0.0, 11.0)))
    assert any(abs(v - 1.0) <= TOL_ARTIK for v in sayilar(str(e.value))), str(e.value)


@K2_XFAIL
def test_k2_metin_yayi_adlandirir():
    """Kapsam 2: "hangi kısıt/öğe tutmuyor" → yayın kimliği 'y' metinde geçer."""
    with pytest.raises(SketchError) as e:
        solve(sabit_yay(b=(0.0, 11.0)))
    assert re.search(r"(?<![\w])y(?![\w])", str(e.value)), str(e.value)


def test_k2_tutmayan_sabit_kisit_sketcherror():
    """Kapsam 2: bilinmeyen yok, kısıt artığı 2 mm (|ca| = 10 ≠ 12) → SketchError, kısıt sırası 0."""
    s = sabit_yay()
    s.constraints.append(Constraint(CT.DISTANCE, ("c", "a"), 12.0))
    with pytest.raises(SketchError) as e:
        solve(s)
    assert 0 in e.value.constraints


# --- K3: öğesiz, yalnız sabit noktalı eskiz → başarılı, DOF = 0 --------------------------------------


@pytest.mark.parametrize("n", [1, 3])
def test_k3_yalniz_sabit_noktalar(n):
    s = Sketch(points={f"p{i}": Point(float(i), 2.0 * i, True) for i in range(n)})
    res = solve(s)
    assert res.dof == 0
    noktalar_degismedi(res, s)


def test_k3_bos_eskiz():
    res = solve(Sketch())
    assert res.dof == 0
    assert res.points == {}


# --- Kapsam 1: denklem yok, bilinmeyen var → SVD'ye girmeden DOF = 2·serbest nokta -------------------


def test_kapsam1_denklemsiz_serbest_nokta():
    s = Sketch(points={"p": Point(1.0, 2.0)})
    res = solve(s)
    assert res.dof == 2
    np.testing.assert_allclose(res.points["p"], [1.0, 2.0], rtol=0, atol=TOL_X)


def test_kapsam1_sabit_yay_yaninda_serbest_nokta():
    s = sabit_yay()
    s.points["q"] = Point(5.0, 5.0)
    res = solve(s)
    assert res.dof == 2
    noktalar_degismedi(res, s)


# K4 (mevcut tests/sketch testleri değişmez): bu dosya başka test dosyasına dokunmaz; CI'da tüm
# tests/sketch koşar.
