"""
SPEC 47d — Plan ekranına kullanıcının STEP parçası: okuma, yön, ham malzeme payları.

Dosya diskte yalnız okuma süresince geçici klasörde durur; parça bellekte tutulur, projeye yazılmaz.
Freze: seçilen parça ekseni yukarı bakar, sınır kutusunun alt köşesi (0, 0, 0). Torna: dönel eksen Z,
arka yüz z = 0. Takımlar plan örneklerinin uydurma alüminyum kütüphanesidir. Birim mm.
"""

from __future__ import annotations

import base64
import binascii
import math
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from cam.model import CamError, CylinderStock, Stock
from tezgah.ekranlar._plan_ornekler import MALZEME, PlanGirdisi, freze_lib, torna_lib

EN_BUYUK_BAYT = 50 * 1024 * 1024
UZANTILAR = (".step", ".stp")
RPM_MAX = 3000.0  # torna G50 sınırı, örnek mille aynı; ekranda değiştirilir

# Yukarı bakacak (torna: öne bakacak) parça ekseni
YONLER: dict[str, tuple[float, float, float]] = {
    "+z": (0, 0, 1),
    "-z": (0, 0, -1),
    "+x": (1, 0, 0),
    "-x": (-1, 0, 0),
    "+y": (0, 1, 0),
    "-y": (0, -1, 0),
}
YON_TUR = {"freze": tuple(YONLER), "torna": ("+z", "-z")}
# (yan, ust, alt) ilk payları [mm]; tornada yan yarıçapta, ust önde, alt arkada (kavrama)
PAY_TUR = {"freze": (2.0, 2.0, 3.0), "torna": (1.0, 2.0, 10.0)}


@dataclass(frozen=True)
class Kurulum:
    """Kullanıcının seçtiği yön ve ham malzeme payları [mm]."""

    tur: str
    yon: str
    yan: float
    ust: float
    alt: float

    def __post_init__(self) -> None:
        if self.tur not in YON_TUR:
            raise CamError(f"İşlem türü 'freze' ya da 'torna' olmalı ({self.tur!r})")
        if self.yon not in YON_TUR[self.tur]:
            raise CamError(f"{self.tur}: yön {self.yon!r} geçersiz (geçerli: {', '.join(YON_TUR[self.tur])})")
        for ad in ("yan", "ust", "alt"):
            v = getattr(self, ad)
            if isinstance(v, bool) or not (math.isfinite(v) and v >= 0):
                raise CamError(f"Ham malzeme payı '{ad}' sıfır ya da büyük bir sayı olmalı ({v})")

    @classmethod
    def ilk(cls, tur: str, yon: str = "+z") -> Kurulum:
        if tur not in PAY_TUR:
            raise CamError(f"İşlem türü 'freze' ya da 'torna' olmalı ({tur!r})")
        return cls(tur, yon, *PAY_TUR[tur])


# ---------------------------------------------------------------- dosya


def dosya_adi(ad: str) -> str:
    """Tarayıcının verdiği addan klasörsüz dosya adı; uzantı STEP değilse CamError."""
    ad = "".join(c for c in ad.replace("\\", "/").rsplit("/", 1)[-1] if c.isprintable()).strip()
    if Path(ad).suffix.lower() not in UZANTILAR:
        raise CamError(f"{ad or 'Dosya'}: Plan ekranı yalnız STEP açar — parçayı .step olarak dışa aktarın")
    return ad


def step_oku(ad: str, icerik: str):
    """Base64 STEP içeriğinden tek katı `Part`. Geçici dosya her durumda silinir."""
    from fileio.parca_oku import parca_oku

    ad = dosya_adi(ad)
    try:
        veri = base64.b64decode(icerik, validate=True)
    except (binascii.Error, ValueError) as e:
        raise CamError(f"{ad}: dosya içeriği bozuk geldi — dosyayı yeniden seçin") from e
    with tempfile.TemporaryDirectory(prefix="tezgah-") as klasor:
        # Diskteki ad sabit (uzun ya da ayrılmış adlar açılmayabilir); hata metni kullanıcının dosyasını anar
        yol = Path(klasor) / "parca.step"
        yol.write_bytes(veri)
        try:
            part = parca_oku(yol, ad=Path(ad).stem)
        except ValueError as e:
            raise CamError(str(e).replace(yol.name, ad, 1)) from e
    n = len(part.shape.solids())
    if n != 1:
        raise CamError(f"{ad}: dosyada {n} katı var — tek parçayı ayrı bir STEP olarak dışa aktarın")
    return part


# ---------------------------------------------------------------- yön ve taşıma


def _tasi(part, x, z):
    """x, z parça eksenleri yeni X ve Z olacak biçimde döndürülmüş parça (öteleme yok)."""
    T = np.eye(4)
    T[:3, :3] = np.array([x, np.cross(z, x), z])
    return part.moved(T)


def _otele(part, d):
    T = np.eye(4)
    T[:3, 3] = d
    return part.moved(T)


def freze_yonu(part, yon: str):
    """`yon` yukarı bakar; sınır kutusunun alt köşesi (0, 0, 0)."""
    z = np.array(YONLER[yon], dtype=float)
    x = np.array([0.0, 1.0, 0.0] if yon[1] == "x" else [1.0, 0.0, 0.0])
    q = _tasi(part, x, z)
    return _otele(q, -np.asarray(q.bbox[0]))


def onerilen_yon(part) -> str:
    """Özelliklerin üstten tanındığı ilk yön (alttan cep ya da yatay delik kalmayan); yoksa "+z"."""
    from cam.features import recognize

    for yon in YONLER:
        try:
            recognize(freze_yonu(part, yon))
        except ValueError:
            continue
        return yon
    return "+z"


def torna_yonu(part, tp, yon: str):
    """Dönel eksen Z, arka yüz z = 0; `yon` "-z" parçayı uçtan uca çevirir."""
    z = np.asarray(tp.axis) * (1.0 if yon == "+z" else -1.0)
    q = _tasi(_otele(part, -np.asarray(tp.origin)), np.asarray(tp.xdir), z)
    return _otele(q, (0.0, 0.0, -float(q.bbox[0][2])))


# ---------------------------------------------------------------- yüklenen parça


class YuklenenParca:
    """Bellekteki parça, kurulumu ve plan girdisi. `degistir` atomiktir (hata → durum değişmez)."""

    def __init__(self, ad: str, dosya: str, part) -> None:
        from cam.turn_profile import turn_profile

        self.ad, self.dosya, self._ham = ad, dosya, part
        self._tp, self._torna_neden = None, None
        try:
            self._tp = turn_profile(part, axis="auto")
        except ValueError as e:
            self._torna_neden = str(e)
        self._kur(self._ilk("freze" if self._tp is None else "torna"))

    def _ilk(self, tur: str) -> Kurulum:
        return Kurulum.ilk(tur, onerilen_yon(self._ham) if tur == "freze" else "+z")

    def _kur(self, k: Kurulum) -> None:
        ortak = {"ad": self.ad, "tur": k.tur, "aciklama": self.dosya, "malzeme": MALZEME}
        if k.tur == "torna":
            if self._tp is None:
                raise CamError(f"Bu parça tornada planlanamaz: {self._torna_neden}")
            p = torna_yonu(self._ham, self._tp, k.yon)
            L = float(p.bbox[1][2])
            R = max(float(s.point(t)[1]) for s in self._tp.section.segments for t in np.linspace(0, 1, 33))
            stok = CylinderStock(D=2 * (R + k.yan), zmin=-k.alt, zmax=L + k.ust)
            g = PlanGirdisi(
                **ortak,
                stok=stok,
                lib=torna_lib(),
                part=p,
                secenekler={"rpm_max": RPM_MAX},
                takim_degistirme=(max(50.0, stok.D / 2 + 20), max(80.0, stok.zmax + 20)),
            )
        else:
            p = freze_yonu(self._ham, k.yon)
            dx, dy, dz = (float(v) for v in p.bbox[1])
            stok = Stock(-k.yan, -k.yan, -k.alt, dx + k.yan, dy + k.yan, dz + k.ust)
            g = PlanGirdisi(**ortak, stok=stok, lib=freze_lib(), part=p)
        self.kurulum, self.girdi = k, g

    def degistir(self, alanlar: dict[str, Any]) -> None:
        """Verilen alanlarla yeni kurulum; tür değişirse kalanlar yeni türün ilk değerleridir."""
        k = self.kurulum
        taban = k if alanlar.get("tur", k.tur) == k.tur else self._ilk(alanlar["tur"])
        self._kur(replace(taban, **alanlar))

    def satir(self) -> dict:
        """`/ornekler` satırı."""
        lo, hi = self.girdi.part.bbox
        return {
            "ad": self.ad,
            "tur": self.kurulum.tur,
            "aciklama": self.dosya,
            "hazir": True,
            "neden": None,
            "parca": True,
            "kurulum": {
                **asdict(self.kurulum),
                "olcu": [float(b - a) for a, b in zip(lo, hi, strict=True)],
                "torna_uygun": self._tp is not None,
                "torna_neden": self._torna_neden,
            },
        }
