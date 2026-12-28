"""
Chatter kararlılık lobu, ölçülmüş FRF ile. SPEC 71.

Frezeleme: Altintas–Budak sıfırıncı mertebe (2 serbestlik, x–y).
    Λ = −1/λ,  κ = Λ_I / Λ_R,  a_lim = −2π Λ_R (1 + κ²) / (N K_t),
    ε = π − 2 atan κ,  T = (ε + 2kπ)/ω_c,  n = 60/(N T)
Tornalama: Tlusty tek yönlü,  a_lim = −1 / (2 K_s Re[G_or(iω_c)]),  Re G_or < 0.
Kaynak: Altintas & Budak, CIRP Annals 44 (1995); Altintas, Manufacturing Automation (2012), bölüm 2–3;
Tlusty, Manufacturing Processes and Equipment (2000), bölüm 9.

Birimler: FRF mm/N, K_t N/mm², paso mm, devir dev/dk, frekans Hz. Hatalar cam.model.CamError
(SPEC'teki "ModelError"; cam paketinin hata sınıfı). FRF verilmezse varsayılan yoktur, hata verilir.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import numpy as np

from cam.model import CamError

if TYPE_CHECKING:
    from cam.frf import FRF, TakimFRF
    from cam.model import MachineProfile, Tool

FRF_GEREKLI = "Chatter lobu için takım ucunun çekiç testi FRF ölçümü gerekir"
K_R_VARSAYILAN = 0.3  # Altintas, çelik için tipik 0.2–0.4
IZGARA = 4001  # devir ızgarasının nokta sayısı


@dataclass(frozen=True)
class Lob:
    n: np.ndarray  # (p,) dev/dk, ızgara
    a_lim: np.ndarray  # (p,) mm, lob zarfı; geçersiz noktalarda değer yok ('gecerli' maskesi)
    gecerli: np.ndarray  # (p,) bool, ölçüm bandından hesaplanabildi mi
    loblar: tuple[tuple[np.ndarray, np.ndarray], ...]  # k başına (n, a)
    K_t: float
    K_r: float
    varsayilan_Kr: bool


def yonsel_katsayilar(phi_st: float, phi_ex: float, K_r: float) -> np.ndarray:
    """Altintas–Budak yönsel katsayı matrisi [[α_xx, α_xy], [α_yx, α_yy]] (φ_st'den φ_ex'e).

    α_xx = ½ [cos 2φ − 2K_r φ + K_r sin 2φ],   α_xy = ½ [−sin 2φ − 2φ + K_r cos 2φ]
    α_yx = ½ [−sin 2φ + 2φ + K_r cos 2φ],      α_yy = ½ [−cos 2φ − 2K_r φ − K_r sin 2φ]
    """

    def ilkel(p: float) -> np.ndarray:
        c2, s2 = math.cos(2 * p), math.sin(2 * p)
        return 0.5 * np.array(
            [
                [c2 - 2 * K_r * p + K_r * s2, -s2 - 2 * p + K_r * c2],
                [-s2 + 2 * p + K_r * c2, -c2 - 2 * K_r * p - K_r * s2],
            ]
        )

    return ilkel(phi_ex) - ilkel(phi_st)


def kesme_katsayisi(malzeme, fz: float, phi_st: float, phi_ex: float) -> float:
    """Kienzle'den eşdeğer teğetsel katsayı K_t = kc11 · h_m^(−mc) [N/mm²] (K7).

    h_m = fz / (φ_ex − φ_st) · (cos φ_st − cos φ_ex). `malzeme` kc11 ve mc özniteliği taşır:
    malzeme.model.Malzeme (66) ya da cam.kuvvet.KienzleMaterial (32); import edilmez (K10).
    kc11 / mc yoksa (None) CamError.
    """
    kc11 = getattr(malzeme, "kc11", None)
    mc = getattr(malzeme, "mc", None)
    ad = getattr(malzeme, "name", getattr(malzeme, "ad", "?"))
    if kc11 is None or mc is None:
        raise CamError(
            f"Malzeme '{ad}' Kienzle katsayısı (kc11, mc) içermiyor — K_t'yi doğrudan verin "
            "ya da malzeme kaydına kc11 ve mc girin"
        )
    if not (math.isfinite(kc11) and kc11 > 0 and math.isfinite(mc) and 0 <= mc < 1):
        raise CamError(f"Malzeme '{ad}': kc11 > 0 ve 0 ≤ mc < 1 olmalı (kc11={kc11}, mc={mc})")
    if fz is None or not (math.isfinite(fz) and fz > 0):
        raise CamError(f"Kienzle K_t için diş başı ilerleme fz > 0 gerekir (fz={fz})")
    if not phi_ex > phi_st:
        raise CamError(f"Daldırma açıları φ_ex > φ_st olmalı (φ_st={phi_st}, φ_ex={phi_ex})")
    h_m = fz / (phi_ex - phi_st) * (math.cos(phi_st) - math.cos(phi_ex))
    if not h_m > 0:
        raise CamError(f"Ortalama talaş kalınlığı pozitif değil (h_m={h_m})")
    return float(kc11 * h_m ** (-mc))


# ---------------------------------------------------------------- ortak yardımcılar


def _devir_araligi(n_aralik: tuple[float, float], profil: MachineProfile | None) -> tuple[float, float]:
    n_lo, n_hi = (float(x) for x in n_aralik)
    if not (math.isfinite(n_lo) and math.isfinite(n_hi) and 0 < n_lo < n_hi):
        raise CamError(f"n_aralik (en küçük, en büyük) ve 0 < en küçük < en büyük olmalı ({n_aralik})")
    if profil is not None:
        if n_hi > profil.rpm_max:
            raise CamError(
                f"n_aralik üst sınırı {n_hi} dev/dk, tezgâh '{profil.name}' en yüksek devri "
                f"{profil.rpm_max} dev/dk'yı aşıyor"
            )
        if n_lo < profil.rpm_min:
            raise CamError(
                f"n_aralik alt sınırı {n_lo} dev/dk, tezgâh '{profil.name}' en düşük devri "
                f"{profil.rpm_min}'in altında"
            )
    return n_lo, n_hi


def _lob_sayisi(lob_sayisi: int) -> int:
    if int(lob_sayisi) != lob_sayisi or lob_sayisi < 1:
        raise CamError(f"lob_sayisi pozitif tam sayı olmalı ({lob_sayisi})")
    return int(lob_sayisi)


def _pozitif(ad: str, x: float) -> float:
    x = float(x)
    if not (math.isfinite(x) and x > 0):
        raise CamError(f"{ad} pozitif ve sonlu olmalı ({ad}={x})")
    return x


def _zarf(n: np.ndarray, egriler: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    """Lob eğrilerinin devir ızgarasındaki zarfı (her n için en küçük a). Kapsanmayan nokta → inf.

    Her eğri sonlu ve devirde tek yönlü (monoton) parçalara bölünür; parça içinde n'ye göre doğrusal ara
    değer alınır. Böylece aynı lobun iki kolu da (devirde geri dönen eğri) ayrı ayrı hesaba girer.
    """
    zarf = np.full(n.shape, np.inf)
    for n_k, a_k in egriler:
        gecerli = np.isfinite(n_k) & np.isfinite(a_k)
        d = np.diff(n_k)
        cift = gecerli[:-1] & gecerli[1:] & (d != 0)
        s = np.where(cift, np.sign(np.where(cift, d, 0.0)), 0.0)
        if not s.any():
            continue
        sinir = np.flatnonzero(np.diff(s) != 0) + 1
        for grup in np.split(np.arange(len(s)), sinir):
            if s[grup[0]] == 0:
                continue
            idx = np.arange(grup[0], grup[-1] + 2)
            n_p, a_p = n_k[idx], a_k[idx]
            if s[grup[0]] < 0:
                n_p, a_p = n_p[::-1], a_p[::-1]
            lo = np.searchsorted(n, n_p[0], side="left")
            hi = np.searchsorted(n, n_p[-1], side="right")
            if hi > lo:
                zarf[lo:hi] = np.minimum(zarf[lo:hi], np.interp(n[lo:hi], n_p, a_p))
    return zarf


def _lob_kur(
    n_lo: float,
    n_hi: float,
    loblar: list[tuple[np.ndarray, np.ndarray]],
    K_t: float,
    K_r: float,
    vars_Kr: bool,
) -> Lob:
    n = np.linspace(n_lo, n_hi, IZGARA)
    zarf = _zarf(n, loblar)
    gecerli = np.isfinite(zarf)
    a_lim = np.where(gecerli, zarf, np.nan)
    return Lob(
        n=n,
        a_lim=a_lim,
        gecerli=gecerli,
        loblar=tuple(loblar),
        K_t=float(K_t),
        K_r=float(K_r),
        varsayilan_Kr=vars_Kr,
    )


# ---------------------------------------------------------------- frezeleme


def _daldirma(ae: float, D: float, yon: str) -> tuple[float, float]:
    """Altintas kuralı: karşı yön φ_st = 0, φ_ex = acos(1 − 2ae/D);
    aynı yön φ_st = acos(2ae/D − 1), φ_ex = π."""
    c = min(1.0, max(-1.0, 1.0 - 2.0 * ae / D))
    if yon == "karsi":
        return 0.0, math.acos(c)
    if yon == "ayni":
        return math.acos(-c), math.pi
    raise CamError(f"yon 'karsi' ya da 'ayni' olmalı ({yon!r})")


def _ortak_bant(frf: TakimFRF) -> tuple[np.ndarray, np.ndarray]:
    """xx ızgarasında, bütün ölçümlerin ortak bandı içinde 2×2 G (q, 2, 2)."""
    olcumler = [x for x in (frf.xx, frf.yy, frf.xy, frf.yx) if x is not None]
    f_lo = max(float(x.f[0]) for x in olcumler)
    f_hi = min(float(x.f[-1]) for x in olcumler)
    f = frf.xx.f[(frf.xx.f >= f_lo) & (frf.xx.f <= f_hi)]
    if len(f) < 2:
        raise CamError(f"FRF ölçümlerinin ortak frekans bandı yok ({f_lo}–{f_hi} Hz)")
    G = np.zeros((len(f), 2, 2), dtype=complex)
    G[:, 0, 0] = frf.xx.at(f)
    G[:, 1, 1] = frf.yy.at(f)
    if frf.xy is not None:
        G[:, 0, 1] = frf.xy.at(f)
    if frf.yx is not None:
        G[:, 1, 0] = frf.yx.at(f)
    return f, G


def _ozdegerler(Phi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """2×2 Φ'nin iki özdeğeri, frekans boyunca sürekli iki aile olarak (karekök dalı izlenir)."""
    tr = Phi[:, 0, 0] + Phi[:, 1, 1]
    det = Phi[:, 0, 0] * Phi[:, 1, 1] - Phi[:, 0, 1] * Phi[:, 1, 0]
    s = np.sqrt(tr**2 - 4.0 * det)
    ters = np.zeros(len(s), dtype=int)
    ters[1:] = (s[1:] * np.conj(s[:-1])).real < 0
    s = np.where(np.cumsum(ters) % 2 == 1, -s, s)
    return 0.5 * (tr + s), 0.5 * (tr - s)


def _freze_egrisi(
    f: np.ndarray, lam: np.ndarray, N: int, K_t: float, k: int
) -> tuple[np.ndarray, np.ndarray]:
    """Lob k: Λ = −1/λ, κ = Λ_I/Λ_R, a = −2π Λ_R (1 + κ²)/(N K_t), ε = π − 2 atan κ, T = (ε + 2kπ)/ω_c."""
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        Lam = -1.0 / lam
        kap = Lam.imag / Lam.real
        a = -2.0 * math.pi * Lam.real * (1.0 + kap**2) / (N * K_t)
        eps = math.pi - 2.0 * np.arctan(kap)
        T = (eps + 2.0 * k * math.pi) / (2.0 * math.pi * f)
        n = 60.0 / (N * T)
    iyi = np.isfinite(a) & (a > 0) & np.isfinite(n) & (n > 0)
    return np.where(iyi, n, np.nan), np.where(iyi, a, np.nan)


def lob_freze(
    frf: TakimFRF | None,
    takim: Tool,
    *,
    ae: float,
    yon: Literal["karsi", "ayni"],
    n_aralik: tuple[float, float],
    fz: float | None = None,
    K_t: float | None = None,
    K_r: float | None = None,
    malzeme=None,  # kc11, mc öznitelikli (Malzeme 66 / KienzleMaterial 32); K_t yoksa gerekir
    lob_sayisi: int = 10,
    profil: MachineProfile | None = None,
) -> Lob:
    """Frezeleme kararlılık lobu (Altintas–Budak sıfırıncı mertebe).

    Not: ae/D < 0.1 iken sıfırıncı mertebe çözüm iyimser olabilir (SPEC 71 karar 3).
    """
    if frf is None:
        raise CamError(FRF_GEREKLI)
    n_lo, n_hi = _devir_araligi(n_aralik, profil)
    m = _lob_sayisi(lob_sayisi)
    D = float(takim.D)
    if not (math.isfinite(ae) and 0 < ae <= D):
        raise CamError(f"Yanal paso ae, 0 < ae ≤ D olmalı (ae={ae}, D={D})")
    N = takim.flutes
    if N is None or N < 1:
        raise CamError(f"Takım '{takim.name}': chatter lobu için ağız sayısı (flutes) gerekir")
    phi_st, phi_ex = _daldirma(ae, D, yon)
    if K_r is None:
        K_r, vars_Kr = K_R_VARSAYILAN, True
    else:
        K_r, vars_Kr = float(K_r), False
        if not (math.isfinite(K_r) and K_r >= 0):
            raise CamError(f"K_r sonlu ve ≥ 0 olmalı (K_r={K_r})")
    if K_t is None:
        if malzeme is None:
            raise CamError("Kesme katsayısı yok: K_t verin ya da kc11/mc içeren malzeme ile fz verin")
        K_t = kesme_katsayisi(malzeme, fz, phi_st, phi_ex)
    K_t = _pozitif("K_t", K_t)

    f, G = _ortak_bant(frf)
    Phi = yonsel_katsayilar(phi_st, phi_ex, K_r) @ G  # (q, 2, 2)
    aileler = _ozdegerler(Phi)
    ayrac = np.array([np.nan])
    loblar = []
    for k in range(m):
        parca = [_freze_egrisi(f, lam, int(N), K_t, k) for lam in aileler]
        n_k = np.concatenate([parca[0][0], ayrac, parca[1][0]])
        a_k = np.concatenate([parca[0][1], ayrac, parca[1][1]])
        loblar.append((n_k, a_k))
    return _lob_kur(n_lo, n_hi, loblar, K_t, K_r, vars_Kr)


# ---------------------------------------------------------------- tornalama


def lob_torna(
    frf: FRF | None,
    *,
    K_s: float | None = None,
    malzeme=None,
    fn: float | None = None,
    u: float = 1.0,
    n_aralik: tuple[float, float],
    lob_sayisi: int = 10,
    profil: MachineProfile | None = None,
) -> Lob:
    """Tornalama kararlılık lobu (Tlusty, tek yönlü).

    a = −1/(2 K_s Re G_or), Re G_or < 0;  ε = 3π + 2 atan(Re G/Im G),  n = 60 f_c/(k + ε/2π).
    K_s verilmezse Kienzle: K_s = kc11 · fn^(−mc) (fn: devir başı ilerleme, talaş kalınlığı ≈ fn).
    """
    if frf is None:
        raise CamError(FRF_GEREKLI)
    n_lo, n_hi = _devir_araligi(n_aralik, profil)
    m = _lob_sayisi(lob_sayisi)
    if K_s is None:
        if malzeme is None:
            raise CamError("Kesme katsayısı yok: K_s verin ya da kc11/mc içeren malzeme ile fn verin")
        K_s = _kienzle_torna(malzeme, fn)
    K_s = _pozitif("K_s", K_s)
    u = float(u)
    if not (math.isfinite(u) and u != 0):
        raise CamError(f"Yön katsayısı u sonlu ve sıfırdan farklı olmalı (u={u})")

    f = frf.f
    G = u * frf.G
    with np.errstate(divide="ignore", invalid="ignore"):
        a = np.where(G.real < 0, -1.0 / (2.0 * K_s * G.real), np.nan)
        eps = 3.0 * math.pi + 2.0 * np.arctan(G.real / G.imag)
    loblar = []
    for k in range(m):
        with np.errstate(divide="ignore", invalid="ignore"):
            n_k = 60.0 * f / (k + eps / (2.0 * math.pi))
        iyi = np.isfinite(a) & np.isfinite(n_k) & (n_k > 0)
        loblar.append((np.where(iyi, n_k, np.nan), np.where(iyi, a, np.nan)))
    return _lob_kur(n_lo, n_hi, loblar, K_s, 0.0, False)


def _kienzle_torna(malzeme, fn: float | None) -> float:
    """Tornada K_s = kc11 · h^(−mc), h ≈ fn (devir başı ilerleme)."""
    kc11 = getattr(malzeme, "kc11", None)
    mc = getattr(malzeme, "mc", None)
    if kc11 is None or mc is None:
        raise CamError("Malzeme Kienzle katsayısı (kc11, mc) içermiyor — K_s'yi doğrudan verin")
    if fn is None or not (math.isfinite(fn) and fn > 0):
        raise CamError(f"Kienzle K_s için devir başı ilerleme fn > 0 gerekir (fn={fn})")
    return float(kc11 * fn ** (-mc))


# ---------------------------------------------------------------- karar


def _a_lim_noktada(lob: Lob, n: float) -> float | None:
    """Zarfın n'deki değeri: ızgara noktasında aynen, arada iki komşu geçerliyse doğrusal; yoksa None."""
    nn = np.asarray(lob.n, dtype=float)
    a = np.asarray(lob.a_lim, dtype=float)
    ok = np.asarray(lob.gecerli, dtype=bool)
    if n < nn[0] or n > nn[-1]:
        return None
    i = int(np.searchsorted(nn, n, side="left"))
    if nn[i] == n:
        return float(a[i]) if ok[i] else None
    if not (ok[i - 1] and ok[i]):
        return None
    t = (n - nn[i - 1]) / (nn[i] - nn[i - 1])
    return float(a[i - 1] + t * (a[i] - a[i - 1]))


def karar(lob: Lob, n: float, ap: float, pay: float = 0.8) -> dict:
    """{"durum": "kararli" | "sinirda" | "kararsiz" | "bilinmiyor", "a_lim", "oneri_n", "oneri_ap"}.

    kararli: ap ≤ pay·a_lim;  sinirda: pay·a_lim < ap ≤ a_lim;  kararsiz: ap > a_lim.
    oneri_n: ap'yi kararlı yapan, n'ye en yakın ızgara devri (yoksa None).
    oneri_ap: n'de kararlı en büyük paso pay·a_lim (bilinmiyorsa None).
    """
    n = _pozitif("n", n)
    ap = _pozitif("ap", ap)
    pay = float(pay)
    if not (math.isfinite(pay) and 0 < pay <= 1):
        raise CamError(f"pay 0 < pay ≤ 1 olmalı (pay={pay})")
    a_lim = _a_lim_noktada(lob, n)
    if a_lim is None:
        durum = "bilinmiyor"
    elif ap <= pay * a_lim:
        durum = "kararli"
    elif ap <= a_lim:
        durum = "sinirda"
    else:
        durum = "kararsiz"

    if durum == "kararli":
        oneri_n = n
    else:
        nn = np.asarray(lob.n, dtype=float)
        a = np.asarray(lob.a_lim, dtype=float)
        ok = np.asarray(lob.gecerli, dtype=bool)
        aday = np.flatnonzero(ok & (ap <= pay * np.where(ok, a, 0.0)))
        oneri_n = float(nn[aday[np.argmin(np.abs(nn[aday] - n))]]) if len(aday) else None
    return {
        "durum": durum,
        "a_lim": a_lim,
        "oneri_n": oneri_n,
        "oneri_ap": None if a_lim is None else pay * a_lim,
    }
