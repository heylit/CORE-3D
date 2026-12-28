"""
Regresyon (DEVIR.md bilinen sorun 1): Plan ekranından Freze ekranına aktarılan iş, Plan'ın indirdiği
programla aynı iş sıfırını ve takım boyu telafisini taşır.

Davranış: `PlanOturumu.isler(bag)` ile kurulan `IsTanimi`'nin G-code'u (`tezgah.kopru.gcode_satirlari`)
baş satırında `G54` içerir ve her takım satırının hemen ardından bir `G43.1 Z<ΔL>` satırı gelir. Değerler,
Plan'ın kendi indirdiği programdaki (`PlanOturumu.gcode(program)`) G43.1 satırlarıyla aynıdır.
`plan_blogu` örneğinde beklenen: T1 Z0, T2 Z-5, T3 Z-12, T11 Z10.
"""

from __future__ import annotations

import re

import pytest

pytest.importorskip("fastapi", reason="[web] kurulu değil (pip install -e .[web])")

from tezgah import kopru  # noqa: E402

po = pytest.importorskip("tezgah.ekranlar._plan_ornekler", reason="47a iskeleti (_plan_ornekler) yok")
pk = pytest.importorskip("tezgah.ekranlar._plan_kopru", reason="47a iskeleti (_plan_kopru) yok")

BEKLENEN = {1: "Z0.", 2: "Z-5.", 3: "Z-12.", 11: "Z10."}
TAKIM = re.compile(r"^T(\d+)\b")

pytestmark = pytest.mark.occt

# Main'de kırmızı: düzeltme gelince bu işaret ayrı bir commit'le kaldırılır.
HATA = pytest.mark.xfail(
    strict=True,
    reason="Plan → Freze aktarımı boy ofsetlerini ve iş sıfırını taşımıyor (DEVIR.md sorun 1)",
)


def _kod_satirlari(satirlar: list[str]) -> list[str]:
    """Yorum satırları (`(...)`) ve boş satırlar dışındaki satırlar."""
    return [s.strip() for s in satirlar if s.strip() and not s.strip().startswith("(")]


def _telafiler(satirlar: list[str]) -> dict[int, str]:
    """Takım no → takım satırının hemen ardındaki `G43.1` satırının Z sözcüğü; yoksa None."""
    sonuc: dict[int, str] = {}
    for i, s in enumerate(satirlar):
        m = TAKIM.match(s)
        if not m:
            continue
        sonraki = satirlar[i + 1].split() if i + 1 < len(satirlar) else []
        z = sonraki[1] if len(sonraki) == 2 and sonraki[0] == "G43.1" else None
        sonuc[int(m.group(1))] = z
    return sonuc


@pytest.fixture(scope="module")
def programlar() -> tuple[list[str], list[str]]:
    """(Plan'ın indirdiği program, Freze'ye aktarılan işin programı) — ikisi de yorumsuz kod satırları."""
    oturum = pk.PlanOturumu(po.ornek("plan_blogu"))
    plan = _kod_satirlari(oturum.gcode(0)["satirlar"])
    _, tanim = oturum.isler(0)
    satirlar, _ = kopru.gcode_satirlari(tanim)
    freze = _kod_satirlari([s["metin"] for s in satirlar])
    return plan, freze


def test_plan_programi_beklenen_telafiler(programlar):
    """Referans: Plan'ın kendi programı G54 ve beklenen G43.1 değerlerini taşır."""
    plan, _ = programlar
    assert "G54" in plan[0].split()
    assert _telafiler(plan) == BEKLENEN


@HATA
def test_freze_isi_g54_icerir(programlar):
    _, freze = programlar
    assert "G54" in freze[0].split(), freze[0]


@HATA
def test_freze_isi_her_takimda_g43_1(programlar):
    """Her takım satırının hemen ardından G43.1; değerler Plan programıyla ve beklenenle aynı."""
    plan, freze = programlar
    assert _telafiler(freze) == BEKLENEN
    assert [s for s in freze if s.startswith("G43.1")] == [s for s in plan if s.startswith("G43.1")]
