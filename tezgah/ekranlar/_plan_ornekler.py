"""
SPEC 47a — Plan ekranının uydurma örnekleri (gizlilik kuralı).

plan_blogu  : SPEC 29 K12 parçası (OCCT), freze, iki bağlama
plan_engelli: elle kurulmuş `Features` (SPEC 29 K6 delikleri + K3 keskin köşeli cep), OCCT'siz
plan_mili   : SPEC 27 K10 profilinden döndürülmüş mil (OCCT, SPEC 28 `turn_profile`), torna

Takımlar SPEC 29 Ek A; GRBL takım boyu ofsetleri için freze takımlarına ortak tutucu (`gauge_length = 60`) ve
`stickout = flute_length + 10` verilir (SPEC 29 testlerinin Ek A kuralıyla aynı). Torna takımlarına SPEC 22
simülasyonunun istediği kesici kenar boyu (`edge_len`) eklenir (Ek A tablosunda yok; uydurma değerler).
"""

from __future__ import annotations

import importlib.util
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from cam.model import (
    CuttingData,
    CylinderStock,
    LatheTool,
    LatheToolKind,
    Stock,
    Tool,
    ToolHolder,
    ToolKind,
    ToolLibrary,
)

ORNEKLER: tuple[str, ...] = ("plan_blogu", "plan_engelli", "plan_mili")

MALZEME = "al"
TUTUCU = ToolHolder("tutucu-ek-a", gauge_length=60.0, profile=((0.0, 20.0), (40.0, 20.0)))
# Örnek kurulmadan listelenen bilgiler (OCCT yokken de)
TUR = {"plan_blogu": "freze", "plan_engelli": "freze", "plan_mili": "torna"}
ACIKLAMA = {
    "plan_blogu": "Cepli ve delikli blok: iki bağlama (alt yüz), kalan malzeme işlemleri",
    "plan_engelli": "Planlanamayan özellikler: havşa, kılavuz, eğik delik, eksik takım ve köşe artığı",
    "plan_mili": "Omuzlu ve kanallı mil: alın, kaba, finiş ve kanal",
}
OCCT_NEDENI = 'OCCT (build123d) kurulu değil: pip install -e ".[cad]"'


@dataclass(frozen=True)
class PlanGirdisi:
    """Planın girdileri. `part` None → `features` ile `plan_mill_features` (OCCT'siz)."""

    ad: str
    tur: str  # "freze" | "torna"
    aciklama: str
    malzeme: str
    stok: Any  # Stock | CylinderStock
    lib: Any  # ToolLibrary
    part: Any = None  # geometry.part.Part | None
    features: Any = None  # cam.features.Features | None (OCCT'siz örnek)
    part_zmin: float | None = None
    secenekler: dict[str, Any] = field(default_factory=dict)  # MillOptions / TurnOptions alanları
    gerektirir: tuple[str, ...] = ()  # "occt"
    takim_degistirme: tuple[float, float] | None = None  # torna (yarıçap, z); None → köprünün sabiti


# ---------------------------------------------------------------- SPEC 29 Ek A takımları


UC_ACISI = 118.0  # matkap uç açısı [derece], Ek A tablosunda yok (genel amaçlı HSS)


def _freze(id: int, ad: str, kind: ToolKind, D: float, L: float, z: int, **cd) -> Tool:
    return Tool(
        id=id,
        name=ad,
        kind=kind,
        D=D,
        flute_length=L,
        flutes=z,
        stickout=L + 10.0,
        holder=TUTUCU,
        tip_angle=UC_ACISI if kind is ToolKind.DRILL else None,
        cutting={MALZEME: CuttingData(**cd)},
    )


def freze_lib() -> ToolLibrary:
    F, M = ToolKind.FLAT, ToolKind.DRILL
    return ToolLibrary(
        [
            _freze(1, "freze16", F, 16, 30, 3, Vc=300, fz=0.08, ap=4, ae=6),
            _freze(2, "freze10", F, 10, 25, 3, Vc=250, fz=0.05, ap=3, ae=4),
            _freze(3, "freze6", F, 6, 18, 3, Vc=200, fz=0.04, ap=2, ae=2.5),
            _freze(4, "freze4", F, 4, 12, 2, Vc=150, fz=0.03, ap=1, ae=1.5),
            _freze(5, "freze3-veri-yok", F, 3, 8, 2, Vc=120, fz=0.02),
            _freze(11, "matkap8", M, 8, 40, 2, Vc=80, fz=0.1),
            _freze(12, "matkap6.6", M, 6.6, 35, 2, Vc=80, fz=0.08),
            _freze(13, "matkap6.8", M, 6.8, 35, 2, Vc=80, fz=0.08),
            _freze(14, "matkap4", M, 4, 25, 2, Vc=70, fz=0.05),
        ]
    )


def torna_lib() -> ToolLibrary:
    def cd(**k):
        return {MALZEME: CuttingData(**k)}

    K = LatheToolKind
    return ToolLibrary(
        [
            LatheTool(
                21, "dis-kaba", K.TURN, 0.8, 3, 93, 80, cutting=cd(Vc=250, fn=0.25, ap=2), edge_len=8.0
            ),
            LatheTool(22, "dis-finis", K.TURN, 0.4, 3, 93, 55, cutting=cd(Vc=300, fn=0.1), edge_len=6.0),
            LatheTool(
                23, "kanal3", K.GROOVE, 0.2, 3, 90, 90, width=3, cutting=cd(Vc=150, fn=0.05), edge_len=5.0
            ),
            LatheTool(24, "ic-kaba", K.BORE, 0.4, 2, 95, 80, cutting=cd(Vc=200, fn=0.15, ap=1), edge_len=6.0),
        ]
    )


# ---------------------------------------------------------------- örnekler


def _oteleme(dz: float) -> np.ndarray:
    T = np.eye(4)
    T[2, 3] = dz
    return T


def plan_blogu() -> PlanGirdisi:
    """SPEC 29 K12: 100×60×20 blok, 40×30 cep (r = 5, [12, 20]), iç cep 16×12 × 4 ([8, 12]), iki Ø8 boydan."""
    from geometry.features import block, hole, pocket

    p = pocket(block(100, 60, 20), 50, 30, 40, 30, 8, r=5)
    p = pocket(p, 50, 30, 16, 12, 12)  # üstten 12: [8, 20]; [12, 20] zaten boş → iç cep [8, 12]
    p = hole(hole(p, 10, 50, 8), 90, 10, 8)
    return PlanGirdisi(
        ad="plan_blogu",
        tur="freze",
        aciklama=ACIKLAMA["plan_blogu"],
        malzeme=MALZEME,
        stok=Stock(-2, -2, -3, 102, 62, 22),
        lib=freze_lib(),
        part=p,
        gerektirir=("occt",),
    )


def plan_engelli() -> PlanGirdisi:
    """Elle kurulmuş özellikler: SPEC 29 K6 delik kümesi + K3 keskin köşeli cep; tek bağlama (stok altı 0)."""
    from cam.features import FaceFeature, Features, HoleFeature, PocketFeature
    from cam.profile import Profile, Region
    from geometry.part import Hole

    asagi = (0.0, 0.0, -1.0)

    def delik(x, y, d, depth, through, axis=asagi, **kw) -> HoleFeature:
        return HoleFeature(
            Hole(origin=(x, y, 20.0), axis=axis, d=d, depth=depth, through=through, **kw), "kayit"
        )

    s, c = math.sin(math.radians(30)), math.cos(math.radians(30))
    features = Features(
        faces=(FaceFeature(z=20.0, depth=2.0, boundary=Profile.rectangle(0, 0, 100, 60)),),
        pockets=(PocketFeature(Region(Profile.rectangle(42, 24, 16, 12)), 12.0, 8.0, 0.0),),
        opens=(),
        holes=(
            delik(15, 15, 8, 20, True),  # kayıtlı Ø8 boydan → T11
            delik(85, 15, 4, 15, False),  # Ø4 × 15 kör → G83
            delik(15, 45, 6.6, 20, True, cbore_d=11.0, cbore_depth=6.4),  # lambalı
            delik(85, 45, 6.6, 20, True, csk_d=12.0, csk_angle=90.0),  # havşalı → havsa_takimi_yok
            delik(28, 30, 6.8, 15, False, thread="M8", thread_d=8.0, pitch=1.25, thread_depth=12.0),
            delik(72, 30, 8, 10, False, axis=(s, 0.0, -c)),  # eğimli → ustten_erisilemez
            delik(50, 52, 5, 10, False),  # Ø5: kütüphanede yok → takim_yok
        ),
    )
    return PlanGirdisi(
        ad="plan_engelli",
        tur="freze",
        aciklama=ACIKLAMA["plan_engelli"],
        malzeme=MALZEME,
        stok=Stock(-2, -2, 0, 102, 62, 22),
        lib=freze_lib(),
        features=features,
        part_zmin=0.0,
    )


def plan_mili() -> PlanGirdisi:
    """SPEC 27 K10: Ø30 × 20 omuz + Ø20 × 40 mil, z ∈ [34, 40]'ta Ø16'ya kanal; stok Ø32, z ∈ [−10, 62]."""
    from geometry.features import cylinder

    govde = cylinder(15, 20).fuse(cylinder(10, 40).moved(_oteleme(20.0)))
    kanal = cylinder(11, 6).cut(cylinder(8, 6)).moved(_oteleme(34.0))
    return PlanGirdisi(
        ad="plan_mili",
        tur="torna",
        aciklama=ACIKLAMA["plan_mili"],
        malzeme=MALZEME,
        stok=CylinderStock(D=32.0, zmin=-10.0, zmax=62.0),
        lib=torna_lib(),
        part=govde.cut(kanal),
        secenekler={"rpm_max": 3000.0},
        gerektirir=("occt",),
    )


KURUCULAR: dict[str, Callable[[], PlanGirdisi]] = {
    "plan_blogu": plan_blogu,
    "plan_engelli": plan_engelli,
    "plan_mili": plan_mili,
}
GEREKTIRIR: dict[str, tuple[str, ...]] = {"plan_blogu": ("occt",), "plan_engelli": (), "plan_mili": ("occt",)}

_kurulan: dict[str, PlanGirdisi] = {}


def ornek(ad: str) -> PlanGirdisi:
    """Adıyla örnek (bir kez kurulur). Bilinmeyen ad → KeyError (uçta 404)."""
    if ad not in KURUCULAR:
        raise KeyError(f"Bilinmeyen plan örneği: {ad!r}")
    if ad not in _kurulan:
        _kurulan[ad] = KURUCULAR[ad]()
    return _kurulan[ad]


def hazir(ad: str) -> str | None:
    """None → örnek bu kurulumda çalışır; metin → neden (ör. "OCCT kurulu değil: pip install -e .[cad]")."""
    if ad not in KURUCULAR:
        raise KeyError(f"Bilinmeyen plan örneği: {ad!r}")
    if "occt" in GEREKTIRIR[ad] and importlib.util.find_spec("build123d") is None:
        return OCCT_NEDENI
    return None
