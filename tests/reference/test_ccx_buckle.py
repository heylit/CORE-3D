"""
SPEC 68a K7 — CalculiX *BUCKLE çapraz kontrolü (C3D10, aynı ağ, ilk 4 yük çarpanı göreli 1e-4).

Testler yalnız SPEC metninden ve arayüzden yazıldı; core/burkulma.py gövdesi okunmadı.
Girdi dosyası testin kendi yazıcısıyla kurulur (ürünün `fileio.calculix`'i kullanılmaz): mesnetler adımdan
önce, `*STEP / *BUCKLE / k`, referans yük `*CLOAD`. ccx yük çarpanlarını `.dat` dosyasına 7 anlamlı
basamakla yazar.

Yalnız basma (λ > 0) karşılaştırılır: ccx çekmede en küçük |λ|'ları değil, başka negatif kökleri verir
(2.21 ile denendi), bu yüzden işaret testi (K5) analitiktir.
Kaynak: CalculiX CrunchiX User's Manual 2.21, *BUCKLE.

ccx yoksa atlanır.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import numpy as np
import pytest

from core.burkulma import buckling
from core.elements import tet10
from core.model import BC, Material, Model
from tests.benchmarks.tet10_ag import kutu_agi10, yuzey_cekmesi10
from tests.benchmarks.tet_ag import yuz_dugumleri
from tests.reference.calculix import CCX
from tests.reference.test_ccx_c3d10 import c3d10_inp

DOFS = ("ux", "uy", "uz")
N_MOD = 4
TOL = 1e-4

needs_ccx = pytest.mark.skipif(CCX is None, reason="CalculiX (ccx) kurulu değil")


def buckle_inp(model: Model, n_mod: int) -> str:
    """Statik C3D10 girdisinin ağ, malzeme, mesnet ve yük blokları + *BUCKLE adımı."""
    ag, adim = c3d10_inp(model).split("*STEP\n*STATIC\n")
    i, j = adim.index("*CLOAD"), adim.index("*NODE PRINT")
    mesnet, yuk = adim[:i], adim[i:j]
    return f"{ag}{mesnet}*STEP\n*BUCKLE\n{n_mod}\n{yuk}*NODE FILE\nU\n*END STEP\n"


def burkulma_carpanlari(dat: str) -> np.ndarray:
    """`.dat` 'B U C K L I N G   F A C T O R' tablosu: mod no, çarpan."""
    _, tablo = dat.split("B U C K L I N G   F A C T O R", 1)
    return np.array([float(v) for v in re.findall(r"^\s*\d+\s+([-+]?\d*\.\d+E[-+]\d+)\s*$", tablo, re.M)])


def ccx_burkulma(model: Model, workdir: Path, n_mod: int) -> np.ndarray:
    (workdir / "model.inp").write_text(buckle_inp(model, n_mod))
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


def konsol(k: int) -> Model:
    """K3 konsolu: 10 × 10 × 200, alt yüz tam tutulu, üst yüze toplam 1000 N basma."""
    m = kutu_agi10(10.0, 10.0, 200.0, k, k, 20 * k, Material("celik", 210_000.0, 0.3), name="konsol")
    m.bcs = [BC(n, d) for n in yuz_dugumleri(m, 2, 0.0) for d in DOFS]
    m.loads = yuzey_cekmesi10(m, 2, 200.0, (0.0, 0.0, -10.0))
    return m


def egik_yuklu_kolon() -> Model:
    """
    Dikdörtgen kesitli (12 × 8 × 90), çarpık ağlı, iki malzemeli kolon; üst yüze basma + enine çekme.
    σ0 Gauss noktaları arasında değişir ve kayma içerir: eleman ortalaması ya da eksik kayma terimi yakalanır.
    """
    L = 90.0
    m = kutu_agi10(12.0, 8.0, L, 2, 2, 9, Material("celik", 210_000.0, 0.3), kaydirma=0.2, tohum=21)
    m.materials.append(Material("al", 70_000.0, 0.33))
    for e in m.elements:
        if np.mean([m.node(n).z for n in e.nodes[:4]]) > L / 2:
            e.material = "al"
    m.bcs = [BC(n, d) for n in yuz_dugumleri(m, 2, 0.0) for d in DOFS]
    m.loads = yuzey_cekmesi10(m, 2, L, (1.5, -1.0, -10.0))
    return m


@needs_ccx
@pytest.mark.parametrize("kur", [lambda: konsol(2), egik_yuklu_kolon], ids=["konsol", "egik-yuklu-kolon"])
def test_buckling_matches_ccx(kur, tmp_path):
    if not hasattr(tet10, "kg"):  # kök conftest.py: kod gelene kadar "uygulanmamış"
        raise NotImplementedError("SPEC 68a aşama 2: tet10.kg henüz yok")
    m = kur()
    lam_ref = ccx_burkulma(m, tmp_path, N_MOD)
    assert lam_ref.shape == (N_MOD,)
    assert np.all(lam_ref > 0.0)
    np.testing.assert_allclose(buckling(m, N_MOD).lam, lam_ref, rtol=TOL)
