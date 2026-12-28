"""
Regresyon: Plan ekranından Freze ekranına aktarılan işin G-code'u, Plan'ın indirdiği program gibi
"örnek takım" uyarısıyla başlar.

Davranış (`PlanOturumu(ornek("plan_blogu")).isler(0)` → `tezgah.kopru`):
- `gcode_satirlari` satır 0: `(` + `ORNEK_TAKIM_NOTU` + `)`, işlemi yok (`islem` None) ve hiçbir harekete
  bağlı değil (`satir_hareket[0]` None).
- `hareketler`'in her `satir` alanı yorum olmayan bir G-code satırını gösterir (not satırı kaymaya yol açmaz).
- `kontroller`'de `gcode_geri_okuma` "tamam" kalır.
- `IsTanimi.notlar` parantez içeremez: `notlar=("A(B",)` → CamError, en geç G-code yazılırken
  (`gcode_satirlari`); bozuk yorum satırı sessizce yazılmaz.
"""

from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("fastapi", reason="[web] kurulu değil (pip install -e .[web])")

from cam.model import CamError  # noqa: E402
from tezgah import kopru  # noqa: E402

po = pytest.importorskip("tezgah.ekranlar._plan_ornekler", reason="47a iskeleti (_plan_ornekler) yok")
pk = pytest.importorskip("tezgah.ekranlar._plan_kopru", reason="47a iskeleti (_plan_kopru) yok")

pytestmark = pytest.mark.occt

# Main'de kırmızı: düzeltme gelince bu işaret ayrı bir commit'le kaldırılır.
HATA = pytest.mark.xfail(strict=True, reason="Plan → Freze G-code'unda ORNEK TAKIM notu yok")


@pytest.fixture(scope="module")
def tanim() -> kopru.IsTanimi:
    _, t = pk.PlanOturumu(po.ornek("plan_blogu")).isler(0)
    return t


def _yorum(metin: str) -> bool:
    return metin.strip().startswith("(")


@HATA
def test_ilk_satir_ornek_takim_notu(tanim):
    G, SH = kopru.gcode_satirlari(tanim)
    assert G[0]["metin"] == f"({pk.ORNEK_TAKIM_NOTU})"
    assert G[0]["metin"] == "(ORNEK TAKIM VE KESME VERISI - KENDI TAKIMINIZLA DENETLEYIN)"
    assert G[0]["islem"] is None
    assert SH[0] is None


def test_hareket_satirlari_yorum_degil(tanim):
    """Her hareketin `satir`'ı yorum olmayan bir satır; satır → hareket eşlemesi onu geri gösterir."""
    G, SH = kopru.gcode_satirlari(tanim)
    H = kopru.hareketler(tanim)
    assert H
    for k, h in enumerate(H):
        s = h["satir"]
        assert isinstance(s, int) and 0 <= s < len(G)
        assert not _yorum(G[s]["metin"]), (k, G[s]["metin"])
        assert SH[s] is not None and SH[s][0] <= k <= SH[s][1]


def test_gcode_geri_okuma_tamam(tanim):
    K = {k["kimlik"]: k for k in kopru.kontroller(tanim)}
    assert K["gcode_geri_okuma"]["durum"] == "tamam"


@HATA
def test_notta_parantez_hata(tanim):
    with pytest.raises(CamError):
        bozuk = dataclasses.replace(tanim, notlar=("A(B",))
        kopru.gcode_satirlari(bozuk)
