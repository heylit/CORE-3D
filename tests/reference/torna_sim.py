"""
Torna G-code'unun bağımsız simülatörü: Fanuc sistem A metni → LinuxCNC `rs274` → talaş kaldırma.

`cam.gcode` ve `cam.sim`'den hiçbir şey import etmez; `cam.model`'den yalnız takım verisi okunur.
Zincir:

1. `fanuc_to_linuxcnc`: sistem A sözcüklerini LinuxCNC torna karşılığına çevirir. Çeviri sözcük
   düzeyindedir; yolu yorumlamak (yay merkezi, çap kipi, kiplilik) rs274'ün işidir.
       G99 → G95        G32 Z F<p> → G33 Z K<p>      G50 S<n> + G96 S<v> → G96 D<n> S<v>
       Tssoo → Tss M6   X çap → G7 (çap kipi)        I, K yarıçap ve bağıl → G91.1
   Tanınmayan her sözcük `SimError` verir. F Fanuc'ta G1 ile G32 arasında ORTAK kiplidir; G33'ün
   hatvesi ise K'dadır. Fark kaybolmasın diye etkin F her kesme satırına açıkça yazılır.
2. `canon`: rs274'ün kanonik çağrıları → `Hareket` listesi (takım, iş mili, ilerleme durumuyla).
3. `Kesit`: (z, x) yarı kesitinde hücre ızgarası. Kesici dışbükey çokgen ⊕ burun dairesidir; doğrusal
   harekette süpürdüğü bölge iki uç konumun dışbükey zarfı ⊕ dairedir (yayda kirişlere bölünür).
   Diş hareketi hatve aralıklı durağan izler bırakır (sabit açıdaki eksenel kesit).
   Parça döndüğü için x < 0'a geçen kesici aynasındaki malzemeyi de keser.

Koordinat: z iş mili ekseni, x yarıçap [mm]. Kaynak: LinuxCNC G-Code Reference (G7, G33, G95, G96);
Fanuc 0i-TF Operatör El Kitabı B-64604EN (sistem A).
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from cam.model import LatheTool, LatheToolKind

RS274 = shutil.which("rs274")


class SimError(Exception):
    """Simülatörün reddettiği program."""


# ------------------------------------------------------------------ 1. Fanuc sistem A → LinuxCNC

_SOZCUK = re.compile(r"([A-Z])([+-]?(?:\d+\.?\d*|\.\d+))")
_G_AYNI = {18: "G18", 21: "G21", 40: "G40", 54: "G54", 99: "G95"}
_HAREKET = {0: "G0", 1: "G1", 2: "G2", 3: "G3", 32: "G33"}


def fanuc_to_linuxcnc(text: str) -> str:
    """Sistem A programını LinuxCNC torna programına çevirir (satır satır)."""
    out = ["G7 G90 G91.1"]
    hareket: str | None = None
    F: str | None = None
    sinir: str | None = None
    for no, ham in enumerate(text.splitlines(), start=1):
        s = "".join(re.sub(r"\([^()]*\)", "", ham).split())
        if s in ("", "%") or re.fullmatch(r"O\d+", s):
            continue
        soz = _SOZCUK.findall(s)
        if "".join(a + b for a, b in soz) != s:
            raise SimError(f"satır {no}: çözülemedi: {ham!r}")
        g = [int(b) for a, b in soz if a == "G"]
        m = [int(b) for a, b in soz if a == "M"]
        w = {a: b for a, b in soz if a not in "GMN"}
        if set(w) - set("XZIKFST") or len(w) != sum(a not in "GMN" for a, _ in soz):
            raise SimError(f"satır {no}: beklenmeyen ya da yinelenen sözcük: {ham!r}")
        kelime: list[str] = []
        devir = None
        for k in g:
            if k in _G_AYNI:
                kelime.append(_G_AYNI[k])
            elif k in _HAREKET:
                hareket = _HAREKET[k]
            elif k in (50, 96, 97):
                devir = k
            else:
                raise SimError(f"satır {no}: G{k} sistem A çevirisinde yok")
        F = w.get("F", F)
        if "T" in w:
            if not re.fullmatch(r"\d{4}", w["T"]) or w["T"][:2] != w["T"][2:]:
                raise SimError(f"satır {no}: T{w['T']} biçimi Tssoo (ss = oo) olmalı")
            kelime.append(f"T{int(w['T'][:2])} M6")
        if devir == 50:
            if "S" not in w or "X" in w or "Z" in w:
                raise SimError(f"satır {no}: G50 yalnız devir sınırı (S) olabilir")
            sinir = w["S"]
        elif devir == 96:
            if sinir is None:
                raise SimError(f"satır {no}: G96'dan önce G50 S yok (devir sınırsız)")
            kelime.append(f"G96 D{sinir} S{w['S']}")
        elif devir == 97:
            kelime.append(f"G97 S{w['S']}")
        elif "S" in w:
            raise SimError(f"satır {no}: G50/G96/G97'siz S")
        kelime += [f"M{k}" for k in m]
        if "X" in w or "Z" in w:
            if hareket is None:
                raise SimError(f"satır {no}: hareket kodu yok")
            kelime.append(hareket)
            kelime += [f"{a}{w[a]}" for a in "XZIK" if a in w]
            if hareket != "G0":
                if F is None:
                    raise SimError(f"satır {no}: ilerlemesiz kesme")
                kelime.append(f"K{F}" if hareket == "G33" else f"F{F}")
        elif "I" in w or "K" in w:
            raise SimError(f"satır {no}: uçsuz yay")
        if kelime:
            out.append(" ".join(kelime))
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ 2. rs274 kanonik çıktısı


@dataclass(frozen=True)
class Hareket:
    """Tezgâhın yaptığı tek hareket. Noktalar (z, x), x yarıçap."""

    tur: str  # "hizli" | "kesme" | "yay" | "dis"
    p0: tuple[float, float]
    p1: tuple[float, float]
    takim: int
    f: float | None  # mm/dev
    yon: str | None  # "M3" | "M4"; None → iş mili duruyor
    S: float  # G97: dev/dk, G96: m/dk
    sinir: float  # G96 devir sınırı; 0 → G97
    merkez: tuple[float, float] | None = None
    donus: float = 0.0  # yayda işaretli süpürme [rad], (z, x) düzleminde ccw +


_CAGRI = re.compile(r"N\.*\s+([A-Z0-9_]+)\((.*)\)\s*$")


def canon(text: str, klasor: Path) -> list[Hareket]:
    """Fanuc torna programını rs274'ten geçirir. İlk konumlama hareketi listeye girmez."""
    if RS274 is None:
        raise SimError("rs274 kurulu değil")
    ngc = Path(klasor) / "torna.ngc"
    ngc.write_text(fanuc_to_linuxcnc(text))
    tbl = Path(klasor) / "torna.tbl"
    tbl.write_text("".join(f"T{i} P{i} D1 ;\n" for i in range(1, 100)))
    r = subprocess.run(
        [RS274, "-g", "-t", str(tbl), "-v", str(Path(klasor) / "torna.var"), str(ngc)],
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
        # LinuxCNC takım verisini $HOME altında paylaşılan bir mmap dosyasında tutar: aynı anda çalışan
        # iki rs274 (pytest -n) birbirini bozar. Her çalıştırma kendi klasörünü kullanır.
        env={**os.environ, "HOME": str(klasor)},
    )
    if "PROGRAM_END" not in r.stdout:
        raise SimError(f"rs274 programı bitiremedi: {(r.stdout + r.stderr)[-600:]}")
    out: list[Hareket] = []
    p: tuple[float, float] | None = None
    takim, secili, f, yon, S, sinir, hatve = 0, 0, None, None, 0.0, 0.0, None
    for satir in r.stdout.splitlines():
        m = _CAGRI.search(satir)
        if m is None:
            continue
        ad, arg = m.groups()
        if ad == "SELECT_TOOL":
            secili = int(arg)
        elif ad == "CHANGE_TOOL":  # argümanı tablo sırasıdır; numara SELECT_TOOL'dadır
            takim = secili
        elif ad == "SET_FEED_RATE":
            f = float(arg)
        elif ad == "SET_SPINDLE_MODE":
            sinir = float(arg.replace(",", " ").split()[1])
        elif ad == "SET_SPINDLE_SPEED":
            S = float(arg.split(",")[1])
        elif ad == "START_SPINDLE_CLOCKWISE":
            yon = "M3"
        elif ad == "START_SPINDLE_COUNTERCLOCKWISE":
            yon = "M4"
        elif ad == "STOP_SPINDLE_TURNING":
            yon = None
        elif ad == "START_SPEED_FEED_SYNC":
            hatve = float(arg.split(",")[0])
        elif ad == "STOP_SPEED_FEED_SYNCH":
            hatve = None
        elif ad in ("STRAIGHT_TRAVERSE", "STRAIGHT_FEED", "ARC_FEED"):
            v = [float(a) for a in arg.split(",")]
            durum = dict(takim=takim, yon=yon, S=S, sinir=sinir)
            if ad == "ARC_FEED":  # (z1, x1, zc, xc, dönüş, y, a, b, c)
                q, c = (v[0], v[1]), (v[2], v[3])
                a0 = math.atan2(p[1] - c[1], p[0] - c[0])
                a1 = math.atan2(q[1] - c[1], q[0] - c[0])
                d = (a1 - a0) % (2 * math.pi) if v[4] > 0 else -((a0 - a1) % (2 * math.pi))
                out.append(Hareket("yay", p, q, f=f, merkez=c, donus=d, **durum))
            else:
                q = (v[2], v[0])
                if p is not None and math.dist(p, q) > 1e-9:
                    if ad == "STRAIGHT_TRAVERSE":
                        out.append(Hareket("hizli", p, q, f=None, **durum))
                    elif hatve is not None:
                        out.append(Hareket("dis", p, q, f=hatve, **durum))
                    else:
                        out.append(Hareket("kesme", p, q, f=f, **durum))
            p = q
    return out


# ------------------------------------------------------------------ 3. kesici ve malzeme

# Fanuc hayali uç → burun merkezinden uca yön (s_z, s_x); B-64604EN "Imaginary tool nose"
_UC = {
    0: (0, 0),
    1: (1, 1),
    2: (-1, 1),
    3: (-1, -1),
    4: (1, -1),
    5: (1, 0),
    6: (0, 1),
    7: (-1, 0),
    8: (0, -1),
}
_UC[9] = (0, 0)


def kesici(tool, boy: float = 60.0) -> tuple[np.ndarray, float]:
    """(çokgen köşeleri − programlanan nokta, burun yarıçapı): kesici bölge = çokgen ⊕ daire."""
    if not isinstance(tool, LatheTool):  # eksenel matkap / punta: uç + koni + gövde, eksende simetrik
        R = tool.D / 2
        h = R / math.tan(math.radians(tool.tip_angle) / 2)
        L = tool.flute_length
        return np.array([(0.0, 0.0), (h, -R), (L, -R), (L, R), (h, R)]), 0.0
    r, L = tool.nose_r, tool.edge_len or boy
    s_z, s_x = _UC[tool.tip]
    ic = s_x > 0 or tool.kind is LatheToolKind.BORE
    if tool.kind is LatheToolKind.GROOVE:
        a = tool.width - 2 * r
        z0 = -a if s_z > 0 else 0.0
        P = np.array([(z0, 0.0), (z0 + a, 0.0), (z0 + a, L), (z0, L)])
    else:  # kenarlar ilerleme yönüyle (−Z) κr ve κr + εr açı yapar
        e = [math.radians(a) for a in (tool.kappa_r, tool.kappa_r + tool.eps_r)]
        P = np.array([(0.0, 0.0), *[(-L * math.cos(a), L * math.sin(a)) for a in e]])
    if ic:
        P = P * (1, -1)
    return P - r * np.array([s_z, s_x]), r


def _zarf(P: np.ndarray) -> np.ndarray:
    """Dışbükey zarf, saat yönünün tersine (Andrew)."""
    p = sorted(set(map(tuple, np.round(P, 12))))
    if len(p) < 3:
        return np.array(p)

    def yarim(ps):
        h: list = []
        for q in ps:
            while len(h) > 1:
                (ax, ay), (bx, by) = h[-2], h[-1]
                if (bx - ax) * (q[1] - ay) - (by - ay) * (q[0] - ax) > 0:
                    break
                h.pop()
            h.append(q)
        return h[:-1]

    return np.array(yarim(p) + yarim(p[::-1]))


def _icinde(Z: np.ndarray, X: np.ndarray, P: np.ndarray, r: float) -> np.ndarray:
    """Noktalar dışbükey çokgen P'ye en çok r uzaklıkta mı? r < 0 → içeride en az |r| derinde."""
    ic = np.full(Z.shape, np.inf)
    d2 = np.full(Z.shape, np.inf)
    for a, b in zip(P, np.roll(P, -1, axis=0), strict=True):
        u = b - a
        L = math.hypot(*u)
        wz, wx = Z - a[0], X - a[1]
        ic = np.minimum(ic, (u[0] * wx - u[1] * wz) / L)
        t = np.clip((wz * u[0] + wx * u[1]) / L**2, 0, 1)
        d2 = np.minimum(d2, (wz - t * u[0]) ** 2 + (wx - t * u[1]) ** 2)
    return ic >= -r if r < 0 else (ic >= 0) | (d2 <= r * r)


class Kesit:
    """Dönen malzemenin (z, x ≥ 0) yarı kesiti; h kenarlı kare hücreler."""

    def __init__(self, D: float, zmin: float, zmax: float, d: float = 0.0, h: float = 0.02) -> None:
        self.h = h
        self.z = np.arange(round((zmax - zmin) / h)) * h + zmin + h / 2
        self.x = np.arange(round(D / 2 / h)) * h + h / 2
        self.dolu = np.broadcast_to(self.x > d / 2, (self.z.size, self.x.size)).copy()

    def _bolge(self, P: np.ndarray, r: float):
        """Süpürülen bölgenin (çokgen P ⊕ r) dolu hücreleri: (dilim z, dilim x, maske)."""
        rr = max(r, 0.0)
        i0, i1 = np.searchsorted(self.z, [P[:, 0].min() - rr, P[:, 0].max() + rr])
        alt = max(0.0, max(P[:, 1].min() - rr, -(P[:, 1].max() + rr)))
        ust = max(P[:, 1].max() + rr, -(P[:, 1].min() - rr))
        j0, j1 = np.searchsorted(self.x, [alt, ust])
        sz, sx = slice(i0, i1), slice(j0, j1)
        Z, X = np.meshgrid(self.z[sz], self.x[sx], indexing="ij")
        if Z.size == 0:
            return sz, sx, np.zeros(Z.shape, bool)
        m = _icinde(Z, X, P, r)
        if P[:, 1].min() - rr < 0:
            m |= _icinde(Z, -X, P, r)
        return sz, sx, m & self.dolu[sz, sx]

    def ilerlet(self, hrk: Hareket, tool) -> float:
        """Kesmede talaşı kaldırır, 0 döner; hızlıda malzemeyle örtüşen alanı [mm²] döner."""
        P, r = kesici(tool)
        if hrk.tur == "hizli":
            # yüzeye teğet geçiş (telafili yol) çarpma sayılmasın: kesici 1,5 hücre küçültülür
            _, _, m = self._bolge(_zarf(np.vstack([P + hrk.p0, P + hrk.p1])), r - 1.5 * self.h)
            return float(m.sum()) * self.h**2
        noktalar = [np.array(hrk.p0), np.array(hrk.p1)]
        if hrk.tur == "dis":
            # Senkron hareket: takım, sabit bir açıdaki yarı kesitten her devirde bir kez geçer, yani
            # p0'dan başlayıp hatve aralıklı durağan izler bırakır. Bitişte durup çekildiği yer halkadır.
            boy = hrk.p1[0] - hrk.p0[0]
            n = math.floor(abs(boy) / hrk.f + 1e-9)
            izler = [noktalar[0] + (math.copysign(k * hrk.f, boy), 0.0) for k in range(n + 1)]
            for a in [*izler, noktalar[1]]:
                sz, sx, m = self._bolge(_zarf(P + a), r)
                self.dolu[sz, sx] &= ~m
            return 0.0
        if hrk.tur == "yay":
            c = np.array(hrk.merkez)
            v = noktalar[0] - c
            R = math.hypot(*v)
            n = max(2, math.ceil(abs(hrk.donus) / (2 * math.acos(max(0.0, 1 - 1e-3 / R)))))
            a = math.atan2(v[1], v[0]) + np.linspace(0, hrk.donus, n + 1)
            noktalar = list(c + R * np.stack([np.cos(a), np.sin(a)], axis=1))
        for a, b in zip(noktalar[:-1], noktalar[1:], strict=True):
            sz, sx, m = self._bolge(_zarf(np.vstack([P + a, P + b])), r)
            self.dolu[sz, sx] &= ~m
        return 0.0

    def fark(self, parca) -> tuple[float, float]:
        """(en derin fazla kesme, en kalın kalan) [mm]. `parca`: yarı kesitin kapalı çokgeni (z, x)."""
        P = np.asarray(parca, dtype=float)
        Z, X = np.meshgrid(self.z, self.x, indexing="ij")
        ic = np.zeros(Z.shape, bool)
        for (z0, x0), (z1, x1) in zip(P, np.roll(P, -1, axis=0), strict=True):
            if x0 == x1:
                continue
            s = (X > min(x0, x1)) & (X <= max(x0, x1))
            ic ^= s & (Z < z0 + (X - x0) * (z1 - z0) / (x1 - x0))
        return self._derin(P, Z, X, ic & ~self.dolu), self._derin(P, Z, X, self.dolu & ~ic)

    @staticmethod
    def _derin(P, Z, X, m) -> float:
        if not m.any():
            return 0.0
        z, x = Z[m], X[m]
        d2 = np.full(z.shape, np.inf)
        for a, b in zip(P, np.roll(P, -1, axis=0), strict=True):
            u = b - a
            LL = float(u @ u)
            if LL == 0 or (a[1] == 0 and b[1] == 0):  # eksen parçanın yüzeyi değildir
                continue
            t = np.clip(((z - a[0]) * u[0] + (x - a[1]) * u[1]) / LL, 0, 1)
            d2 = np.minimum(d2, (z - a[0] - t * u[0]) ** 2 + (x - a[1] - t * u[1]) ** 2)
        return math.sqrt(float(d2.max()))


@dataclass
class Sonuc:
    kesit: Kesit
    hareketler: list[Hareket]
    carpma: list[str]  # malzemeden geçen hızlı hareketler
    durum: list[str]  # iş mili / ilerleme hataları


def calistir(text: str, takimlar: dict[int, object], kesit: Kesit, klasor: Path) -> Sonuc:
    """Programı rs274'ten geçirip malzeme üzerinde yürütür."""
    hs = canon(text, klasor)
    carpma, durum = [], []
    for i, m in enumerate(hs):
        yer = f"{i}: T{m.takim} {m.tur} (z, x) = {m.p0} → {m.p1}"
        if m.tur == "hizli":
            if m.takim == 0:
                continue
            dz, dx = abs(m.p1[0] - m.p0[0]), abs(m.p1[1] - m.p0[1])
            if min(dz, dx) > 1e-3:
                durum.append(f"{yer}: iki eksenli G0 (Fanuc'ta doğrusal olmayabilir)")
            A = kesit.ilerlet(m, takimlar[m.takim])
            if A > 0:
                carpma.append(f"{yer}: hızlıda {A:.4f} mm² malzeme")
            continue
        if m.yon is None or m.S <= 0:
            durum.append(f"{yer}: iş mili dönmeden kesme")
        if not m.f:
            durum.append(f"{yer}: ilerleme yok")
        kesit.ilerlet(m, takimlar[m.takim])
    return Sonuc(kesit, hs, carpma, durum)
