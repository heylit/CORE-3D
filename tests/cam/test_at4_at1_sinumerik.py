"""SPEC AT4 K5 ikinci yarısı: AT1 örneği (havşalı + M8 delikli blok) Sinumerik profiliyle uçtan uca.

AT1 planı (`cam/plan.py`, G82 havşa + G84 kılavuz) `post(..., cycles=True)` ile Sinumerik'e yazılır:
`MCALL CYCLE82` / `MCALL CYCLE84` (PIT = 1.25), `read_sinumerik` ile okunur, havşa ve
kılavuz dipleri plandakiyle aynı, okunan delik yolları simülasyonda (SPEC 05) çarpışmasız.
Örnek ve takımlar AT1 testlerinden (`tests/cam/test_plan_kilavuz_havsa.py`);
`cam/post/` uygulama gövdeleri okunmadı.
Örnekte delikler yüzeylenmiş üstte (z = 20), ham stok üstü 22, R = 21: RFP ham stok üstü alınırsa SDIS < 0
olur; test yalnız RFP + SDIS = R ve SDIS ≥ 0'ı ister.
"""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from cam.model import Wcs
from cam.plan import MillOptions
from cam.post import builtin_machines, post, read_sinumerik
from tests.cam.test_plan_kilavuz_havsa import (
    Z_E,
    _ornek_ozellikleri,
    havsa_takimi,
    kilavuz_takimi,
    lib_ile,
    plan,
    turden,
)

SIN_M = "ORNEK-SINUMERIK-DIK"
Z_KAYMA = -200.0  # iş sıfırı makinede (0, 0, −200): örnek profilin Z kursu [−500, 0] içinde


def _cagri(text: str, ad: str) -> list[str]:
    c = [[a.strip() for a in m.group(1).split(",")] for m in re.finditer(rf"\b{ad}\(([^)]*)\)", text)]
    assert len(c) == 1, f"{ad} çağrısı {len(c)} kez"
    return c[0]


@pytest.mark.xfail(
    strict=True,
    reason="AT4 K5: stock_top yokken RFP ham stok üstü (22) alınıyor, R = 21 → SDIS < 0 CamError",
)
@pytest.mark.parametrize("kaynak", ["kopya", "ornek"])
def test_K5_at1_ornegi_sinumerik_uctan_uca(kaynak):
    from cam.sim.simulate import simulate

    features, stok = _ornek_ozellikleri(kaynak)
    p = plan(
        features, stock=stok, lib=lib_ile(havsa_takimi(), kilavuz_takimi()), options=MillOptions(n_max=10_000)
    )
    hv, kl = turden(p, "havsa"), turden(p, "kilavuz")
    assert len(hv) == 1 and len(kl) == 1
    assert kl[0].op.z == pytest.approx(Z_E - 14.5, abs=1e-9)

    m = builtin_machines()[SIN_M]
    setup = replace(p.setups[0], wcs=Wcs("G54", (0.0, 0.0, Z_KAYMA)))
    ops = p.ops_for(0)
    text = post(ops, m, setup, cycles=True)
    eps = 0.5 * 10.0 ** (-m.decimals) + 1e-9

    satirlar = [s.strip() for s in text.splitlines()]
    assert sum(s.startswith("MCALL CYCLE82(") for s in satirlar) == 1
    assert sum(s.startswith("MCALL CYCLE84(") for s in satirlar) == 1
    assert "M29" not in text
    c82, c84 = _cagri(text, "CYCLE82"), _cagri(text, "CYCLE84")
    for a, o in ((c82, hv[0]), (c84, kl[0])):
        # Delikler yüzeylenmiş üstte (Z_E = 20), ham stok üstü 22: RFP + SDIS = R, SDIS ≥ 0 (Siemens)
        assert float(a[1]) + float(a[2]) == pytest.approx(o.op.r, abs=2 * eps)
        assert float(a[2]) >= 0
        assert float(a[1]) <= setup.stock.zmax + eps
        assert float(a[3]) == pytest.approx(o.op.z, abs=eps)  # DP = mutlak dip
        assert a[4] == ""  # DPR boş
    assert float(c82[5]) == pytest.approx(hv[0].op.dwell, abs=1e-9)  # DTB [s]
    assert float(c84[8]) == pytest.approx(1.25, abs=1e-9)  # PIT
    assert float(c84[10]) == pytest.approx(kl[0].op.rpm, abs=1e-9)  # SST

    tools = {o.tool.id: o.tool for o in ops}
    yollar = read_sinumerik(text, tools)
    for o in (hv[0], kl[0]):
        z_min = min(mv.end[2] for tp in yollar if tp.tool.id == o.tool_id for mv in tp.moves)
        assert z_min == pytest.approx(o.op.z, abs=eps)

    sonuc = simulate(yollar, stok)
    delik_takimlari = {o.tool_id for o in p.ops if o.kind in ("delik", "havsa", "kilavuz")}
    assert {15, 16} <= delik_takimlari
    assert [c for c in sonuc.collisions if yollar[c.op].tool.id in delik_takimlari] == []
