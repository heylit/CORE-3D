"""
Takım ucu FRF'si (frekans tepki fonksiyonu): ölçüm CSV'si ve modal parametre okuma. SPEC 71.

Birimler: frekans Hz, G mm/N. Kod birim dönüştürmez; CSV başlığında '# birim: mm/N' zorunludur.
Modal model:  G(iω) = Σ 1 / (k_r (1 − r² + 2iζ_r r)),  r = ω/ω_n
Ölçüm bandı dışına ekstrapolasyon yapılmaz. Hatalar cam.model.CamError.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from cam.model import CamError

BIRIM = "mm/N"


def _dogrula(f: np.ndarray, G: np.ndarray, nerede: str) -> None:
    """Frekans 1-boyutlu, sonlu, kesin artan; G aynı boyda ve sonlu olmalı."""
    if f.ndim != 1 or f.shape != G.shape:
        raise CamError(f"{nerede}: f ve G aynı uzunlukta tek boyutlu dizi olmalı ({f.shape}, {G.shape})")
    if len(f) < 2:
        raise CamError(f"{nerede}: en az iki frekans noktası gerekir ({len(f)})")
    if not np.all(np.isfinite(f)):
        raise CamError(f"{nerede}: frekans değerleri sonlu olmalı")
    if not np.all(np.isfinite(G)):
        i = int(np.flatnonzero(~np.isfinite(G))[0])
        raise CamError(f"{nerede}: G sonlu değil (f = {f[i]} Hz)")
    if not np.all(np.diff(f) > 0):
        i = int(np.flatnonzero(np.diff(f) <= 0)[0])
        raise CamError(
            f"{nerede}: frekans kesin artan olmalı ({f[i]} Hz'den sonra {f[i + 1]} Hz geliyor) — "
            "satırları artan frekansa göre sıralayın, tekrar edenleri silin"
        )


@dataclass(frozen=True)
class FRF:
    f: np.ndarray  # (q,) Hz, artan
    G: np.ndarray  # (q,) karmaşık, mm/N

    def __post_init__(self) -> None:
        f = np.asarray(self.f, dtype=float)
        G = np.asarray(self.G, dtype=complex)
        _dogrula(f, G, "FRF")
        object.__setattr__(self, "f", f)
        object.__setattr__(self, "G", G)

    def at(self, f: np.ndarray) -> np.ndarray:
        """Ölçüm bandı içinde doğrusal ara değer (Re ve Im ayrı); bant dışı → CamError."""
        q = np.asarray(f, dtype=float)
        if q.size and (not np.all(np.isfinite(q)) or q.min() < self.f[0] or q.max() > self.f[-1]):
            raise CamError(
                f"FRF ölçüm bandı {self.f[0]}–{self.f[-1]} Hz; "
                "bant dışındaki frekansa ekstrapolasyon yapılmaz"
            )
        return np.interp(q, self.f, self.G.real) + 1j * np.interp(q, self.f, self.G.imag)


def _birim(satir: str) -> str | None:
    """'# birim: mm/N' satırından birimi döndürür; birim satırı değilse None."""
    govde = satir.lstrip("#").strip()
    if not govde.lower().startswith("birim"):
        return None
    _, _, deger = govde.partition(":")
    return deger.strip()


def frf_csv(yol) -> FRF:
    """'f_Hz, Re, Im' sütunlu CSV (mm/N, artan frekans). '#' ile başlayan satırlar yorumdur."""
    birim = None
    f: list[float] = []
    G: list[complex] = []
    with open(yol, encoding="utf-8", newline="") as fh:
        for no, satir in enumerate(csv.reader(fh), start=1):
            if not satir or not "".join(satir).strip():
                continue
            if satir[0].lstrip().startswith("#"):
                b = _birim(",".join(satir))
                if b is not None:
                    birim = b
                continue
            if len(satir) < 3:
                raise CamError(f"FRF CSV '{yol}' satır {no}: 'f_Hz, Re, Im' üç sütun bekleniyor")
            try:
                fi, re, im = (float(x) for x in satir[:3])
            except ValueError as e:
                raise CamError(f"FRF CSV '{yol}' satır {no}: sayı okunamadı ({satir[:3]})") from e
            f.append(fi)
            G.append(complex(re, im))
    if birim is None:
        raise CamError(f"FRF CSV '{yol}': başlıkta '# birim: {BIRIM}' satırı zorunlu")
    if birim != BIRIM:
        ek = " — değerleri 1000 ile çarpıp mm/N olarak kaydedin" if birim == "m/N" else ""
        raise CamError(
            f"FRF CSV '{yol}': birim '{birim}', yalnız {BIRIM} okunur (kod birim dönüştürmez); "
            f"değerleri mm/N'e çevirip kaydedin{ek}"
        )
    f_arr = np.array(f, dtype=float)
    G_arr = np.array(G, dtype=complex)
    _dogrula(f_arr, G_arr, f"FRF CSV '{yol}'")
    return FRF(f=f_arr, G=G_arr)


def frf_modal(modlar: Sequence[tuple[float, float, float]], f: np.ndarray) -> FRF:
    """Mod başına (f_n [Hz], ζ, k [N/mm]) ile G(iω) = Σ 1 / (k (1 − r² + 2iζr)), r = f/f_n."""
    if not modlar:
        raise CamError("frf_modal: en az bir mod (f_n, ζ, k) gerekir")
    f = np.asarray(f, dtype=float)
    G = np.zeros(f.shape, dtype=complex)
    for f_n, zeta, k in modlar:
        if not (
            np.isfinite(f_n) and f_n > 0 and np.isfinite(k) and k > 0 and np.isfinite(zeta) and zeta >= 0
        ):
            raise CamError(f"frf_modal: mod (f_n={f_n}, ζ={zeta}, k={k}) için f_n > 0, k > 0, ζ ≥ 0 olmalı")
        r = f / f_n
        G = G + 1.0 / (k * (1.0 - r**2 + 2j * zeta * r))
    return FRF(f=f, G=G)


@dataclass(frozen=True)
class TakimFRF:
    xx: FRF
    yy: FRF
    xy: FRF | None = None
    yx: FRF | None = None
