"""
Bağımsız G-code simülatörü: program metni → kesilen parça (çapraz kontrol, inceleme bulgusu Y1).

`gcode_ref` hareketleri CAM modeliyle karşılaştırır; model yanlışsa (ör. delik parçadan çıkmıyorsa) iki taraf
yine aynıdır. Burada hareketler ham malzemeden kesilir ve sonuç **parçanın kendi ölçüleriyle**
karşılaştırılır.
`cam.gcode`, `cam.sim`, `cam.ops2d` ve `cam.plan`'dan HİÇBİR ŞEY import edilmez.

Hareketlerin kaynağı:
- `rs274_run`: LinuxCNC'nin kendi yorumlayıcısı (`rs274`), gerçek takım boyları ve iş sıfırıyla;
- `gcode_ref.RefMachine`: rs274 kurulu değilse.

Malzeme modeli: hücre ortasında yükseklik haritası `z(x, y)`.
- Yatay doğru parçası: takım ekseninin parçaya uzaklığı r < R olan hücrelerde z ← min(z, z_uç + h(r)).
- h(r): düz frezede 0; matkapta uç konisi h = r / tan(φ/2).
- Yay: kiriş sehimi R − √(R² − (c/2)²) ≤ SEHIM olacak kadar kiriş. Eğimli hareket: dz ≤ DZ parçalar,
  her parçada alçak uç.
Harita alttan oyuk (undercut) gösteremez; 3 eksen frezede gerekmez.
"""

from __future__ import annotations

import math
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from tests.reference.gcode_ref import Canon, Event, Trace

SEHIM = 1e-3  # mm, yayı kirişe bölme hatası
DZ = 0.02  # mm, eğimli harekette alt parça başına Z farkı
TOL_Z = 1e-3  # mm, temas eşiği (3 ondalık yuvarlama)
INC = 25.4  # rs274 takım tablosunu inç okur


@dataclass(frozen=True)
class SimTool:
    """Simülatörün takımı. `phi`: matkap tam uç açısı [derece], None → düz uç."""

    D: float
    flute: float  # kesici boy
    phi: float | None = None
    L: float = 100.0  # ölçü boyu (mil burnundan uca), G43 tablosu
    govde: tuple[tuple[float, float], ...] = ()  # (uçtan yükseklik, yarıçap): bu yükseklikten yukarısı

    def h(self, r: np.ndarray) -> np.ndarray:
        """Kesen yüzeyin uçtan yüksekliği, eksenden r uzakta."""
        if self.phi is None:
            return np.zeros_like(r)
        return r / math.tan(math.radians(self.phi) / 2)


# ------------------------------------------------------------------ LinuxCNC rs274

_SATIR = re.compile(r"^\s*\d+\s+N\S*\s+([A-Z0-9_]+)\((.*)\)\s*$")


def rs274_run(
    text: str,
    tools: dict[int, SimTool],
    tmp: Path,
    wcs=(-200.0, -150.0, -400.0),
    grbl_ref: int | None = None,
    exe: str = "rs274",
) -> Trace:
    """Programı LinuxCNC `rs274` ile yürütür; hareketler iş koordinatında, takım ucuna göre.

    Operatörün yaptığı ayarlar taklit edilir: iş sıfırı (G54..G59 hepsine `wcs`, `G10 L2`) ve takım
    boyları (`L`) gerçek değerlerdir, böylece `G53 Z0` ve eksik / yanlış `G43 H` görünür.
    '%' ve 'O' satırları LinuxCNC'de farklı anlamda olduğundan atılır; Fanuc `M29` LinuxCNC'de yoktur.
    `grbl_ref`: program GRBL ise iş sıfırı Z'sinin alındığı referans takım. GRBL'de takım `T<n> M0` duruşunda
    elle takılır; LinuxCNC'de aynı iş `T<n> M6`'dır, satırlar öyle verilir. Boy ofseti L_n − L_ref olmalıdır.
    `Canon.tlo`: etkin boy ofseti takılı takımın boyuna eşitse o takım, değilse None.
    """
    body = [
        ln for ln in text.splitlines() if ln.strip() != "%" and not re.match(r"^(N\d+\s*)?(O\d|M29\b)", ln)
    ]
    L_ref = 0.0
    if grbl_ref is not None:
        L_ref = tools[grbl_ref].L
        body = [re.sub(r"^(T\d+)( M0)?$", r"\1 M6", ln) for ln in body]
    x, y, z = wcs
    ayar = ["G21"] + [f"G10 L2 P{p} X{x} Y{y} Z{z}" for p in range(1, 7)]
    src, tbl = tmp / "prog.ngc", tmp / "tool.tbl"
    src.write_text("\n".join(ayar + body) + "\n")
    tbl.write_text("".join(f"T{i} P{i} D{t.D / INC:.8f} Z{t.L / INC:.8f} ;\n" for i, t in tools.items()))
    out = subprocess.run(
        [exe, "-g", "-t", str(tbl), str(src)],
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
        cwd=tmp,
        env={**os.environ, "HOME": str(tmp)},  # $HOME/.tool.mmap paralel koşularda paylaşılmasın
    )
    tr = _canon_oku(out.stdout, {i: t.L - L_ref for i, t in tools.items()})
    if not any(e.kind == "end" for e in tr.events):
        raise RuntimeError(f"rs274 programı bitiremedi:\n{out.stdout[-800:]}\n{out.stderr[-1500:]}")
    return tr


def _canon_oku(cikti: str, boylar: dict[int, float]) -> Trace:
    """rs274 kanonik çağrı listesi → Trace. `boylar`: takım → beklenen boy ofseti [mm]."""
    moves: list[Canon] = []
    events: list[Event] = []
    p: np.ndarray | None = None
    feed = rpm = None
    secili = tool = tlo = wcs = None
    donuyor = False
    for satir in cikti.splitlines():
        m = _SATIR.match(satir)
        if m is None:
            continue
        ad, a = m[1], [s for s in re.split(r"[,\s]+", m[2]) if s]
        if ad == "SET_FEED_RATE":
            feed = float(a[0])
        elif ad == "SET_SPINDLE_SPEED":
            rpm = float(a[-1])
        elif ad == "START_SPINDLE_CLOCKWISE":
            donuyor = True
        elif ad == "STOP_SPINDLE_TURNING":
            donuyor = False
        elif ad == "SET_G5X_OFFSET":
            wcs = f"G{53 + int(a[0])}"
        elif ad == "SELECT_TOOL":
            secili = int(a[0])
        elif ad == "CHANGE_TOOL":  # argümanı takım tablosundaki sıra; numara SELECT_TOOL'da
            tool = secili
            events.append(
                Event("tool_change", 0, p, {"tool": tool, "spindle_on": donuyor, "implied_stop": True})
            )
        elif ad == "USE_TOOL_LENGTH_OFFSET":
            dL = float(a[2])
            tlo = tool if tool in boylar and abs(boylar[tool] - dL) < 1e-3 else None
        elif ad == "PROGRAM_END":
            events.append(Event("end", 0, p, {}))
        elif ad in ("STRAIGHT_TRAVERSE", "STRAIGHT_FEED", "ARC_FEED"):
            v = [float(s) for s in a]
            ortak = dict(spindle_on=donuyor, rpm=rpm, tool=tool, tlo=tlo, wcs=wcs)
            if ad == "ARC_FEED":
                p1 = np.array([v[0], v[1], v[5]])
                moves.append(
                    Canon("arc", p, p1, 0, feed, (v[2], v[3]), v[4] > 0, int(abs(v[4])) - 1, **ortak)
                )
            else:
                p1 = np.array(v[:3])
                hizli = ad == "STRAIGHT_TRAVERSE"
                if p is not None and np.linalg.norm(p1 - p) > 1e-9:
                    moves.append(
                        Canon("rapid" if hizli else "feed", p, p1, 0, None if hizli else feed, **ortak)
                    )
            p = p1
    return Trace(moves, events)


# ------------------------------------------------------------------ malzeme kaldırma


@dataclass
class Kesim:
    """Simülasyon sonucu: hücre ortaları X, Y, yükseklik z; `ihlal`: (kod, mesaj)."""

    X: np.ndarray
    Y: np.ndarray
    z: np.ndarray
    ihlal: list[tuple[str, str]] = field(default_factory=list)
    a_p: dict[int, float] = field(default_factory=dict)  # takım → en büyük eksenel kavrama


def _parcalar(c: Canon) -> list[tuple[np.ndarray, np.ndarray]]:
    """Hareket → doğru parçaları (yay kirişlere, eğim dz ≤ DZ adımlara bölünür)."""
    if c.kind == "arc":
        cx, cy = c.center
        a0 = math.atan2(c.p0[1] - cy, c.p0[0] - cx)
        a1 = math.atan2(c.p1[1] - cy, c.p1[0] - cx)
        R = math.hypot(c.p0[0] - cx, c.p0[1] - cy)
        s = (a1 - a0) % (2 * math.pi) if c.ccw else -((a0 - a1) % (2 * math.pi))
        if abs(s) < 1e-7:  # uçlar aynı: tam daire
            s = 2 * math.pi if c.ccw else -2 * math.pi
        s += math.copysign(2 * math.pi * c.turns, s)
        d = 2 * math.acos(max(0.0, 1 - SEHIM / R)) if R > SEHIM else math.pi
        n = max(1, math.ceil(abs(s) / d), math.ceil(abs(c.p1[2] - c.p0[2]) / DZ))
        t = np.linspace(0, 1, n + 1)
        z = c.p0[2] + t * (c.p1[2] - c.p0[2])
        P = np.c_[cx + R * np.cos(a0 + s * t), cy + R * np.sin(a0 + s * t), z]
    else:
        xy = math.hypot(*(c.p1[:2] - c.p0[:2]))
        n = 1 if xy < 1e-9 else max(1, math.ceil(abs(c.p1[2] - c.p0[2]) / DZ))
        P = c.p0 + np.linspace(0, 1, n + 1)[:, None] * (c.p1 - c.p0)
    return list(zip(P[:-1], P[1:], strict=True))


class _Harita:
    def __init__(self, stok, tutucular, cell: float) -> None:
        kutular = [stok, *tutucular]
        x0, y0 = min(k[0] for k in kutular), min(k[1] for k in kutular)
        x1, y1 = max(k[3] for k in kutular), max(k[4] for k in kutular)
        self.x = x0 + cell * (np.arange(round((x1 - x0) / cell)) + 0.5)
        self.y = y0 + cell * (np.arange(round((y1 - y0) / cell)) + 0.5)
        self.X, self.Y = np.meshgrid(self.x, self.y, indexing="ij")
        self.z = np.full(self.X.shape, -np.inf)
        self.z[self._ic(stok)] = stok[5]
        self.fix = np.full(self.X.shape, -np.inf)  # bağlama elemanlarının üstü: kesilmez
        for k in tutucular:
            ic = self._ic(k)
            self.fix[ic] = np.maximum(self.fix[ic], k[5])

    def _ic(self, k) -> np.ndarray:
        return (self.X > k[0]) & (self.X < k[3]) & (self.Y > k[1]) & (self.Y < k[4])

    def uzaklik(self, a: np.ndarray, b: np.ndarray, R: float):
        """ab parçasına (XY) uzaklığı R'den küçük olabilecek hücreler: (dilim, r)."""
        i0, i1 = np.searchsorted(self.x, [min(a[0], b[0]) - R, max(a[0], b[0]) + R])
        j0, j1 = np.searchsorted(self.y, [min(a[1], b[1]) - R, max(a[1], b[1]) + R])
        s = np.s_[i0:i1, j0:j1]
        X, Y = self.X[s], self.Y[s]
        d = b[:2] - a[:2]
        L2 = float(d @ d)
        t = 0.0 if L2 < 1e-18 else np.clip(((X - a[0]) * d[0] + (Y - a[1]) * d[1]) / L2, 0, 1)
        return s, np.hypot(X - a[0] - t * d[0], Y - a[1] - t * d[1])


def kes(trace: Trace, stok, tools: dict[int, SimTool], tutucular=(), cell: float = 0.25, z0=None) -> Kesim:
    """Hareketleri ham malzemeden keser. `stok`, `tutucular`: (x0, y0, z0, x1, y1, z1) kutuları.

    `z0(X, Y)`: verilirse kesimden önceki yükseklik (ikinci bağlama). İhlal kodları:
    'hizli' hızlı hareket malzemeye giriyor, 'baglama' takım bağlamaya değiyor, 'kesici_boy' kesici boydan
    derin kesiyor, 'govde' sap / tutucu malzemeye ya da bağlamaya değiyor.
    """
    H = _Harita(stok, tutucular, cell)
    if z0 is not None:
        H.z = np.where(np.isfinite(H.z), z0(H.X, H.Y), H.z)
    out = Kesim(H.X, H.Y, H.z)
    for k, c in enumerate(trace.moves):
        t = tools[c.tool] if c.tool in tools else None
        if t is None:
            if c.kind != "rapid":
                out.ihlal.append(("takim", f"hareket {k}: takımsız kesme"))
            continue
        kodlar: dict[str, str] = {}
        R = t.D / 2
        for a, b in _parcalar(c):
            z = min(a[2], b[2])
            s, r = H.uzaklik(a, b, R)
            ic = r < R
            uc = z + t.h(r)
            m = H.z[s]
            fazla = np.where(ic, m - uc, -np.inf).max(initial=-np.inf)
            yer = f"hareket {k} T{c.tool} {np.round(c.p0, 3)} → {np.round(c.p1, 3)}"
            if c.kind == "rapid" and fazla > TOL_Z:
                kodlar["hizli"] = f"{yer}: hızlı harekette {fazla:.3f} mm malzeme"
            if np.where(ic, H.fix[s] - uc, -np.inf).max(initial=-np.inf) > TOL_Z:
                kodlar["baglama"] = f"{yer}: bağlamaya değiyor"
            derin = np.where(ic, m - z, -np.inf).max(initial=-np.inf)
            if derin > t.flute + TOL_Z:
                kodlar["kesici_boy"] = f"{yer}: {derin:.2f} mm derin, kesici boy {t.flute}"
            if c.kind != "rapid":
                out.a_p[c.tool] = max(out.a_p.get(c.tool, 0.0), float(derin))
            H.z[s] = np.where(ic, np.minimum(m, uc), m)
            for h, rg in t.govde:
                sg, rr = H.uzaklik(a, b, rg)
                ust = np.where(rr < rg, np.maximum(H.z[sg], H.fix[sg]), -np.inf).max(initial=-np.inf)
                if ust > z + h + TOL_Z:
                    kodlar["govde"] = f"{yer}: gövde (r={rg}, h={h}) {ust - z - h:.2f} mm içeride"
        out.ihlal += kodlar.items()
    return out


@dataclass
class Fark:
    """Parçayla fark: `dalma` parçadan fazla kesilen, `kalan` kesilmeyen en büyük yükseklik [mm]."""

    dalma: float
    kalan: float
    kalan_hacim: float
    yer_dalma: tuple[float, float]
    yer_kalan: tuple[float, float]


def karsilastir(k: Kesim, hedef, pay: float) -> Fark:
    """Kesilen yükseklik ile parçanın `hedef(X, Y)` yüksekliği (parça dışı: nan).

    Duvara `pay` kadar yakın hücreler atlanır: komşuluğunda hedef değişiyorsa hücre duvardadır.
    Bu, duvar konumunu ± `pay` ile sınar; `pay` = 0 hücre ortasında kesin karşılaştırmadır.
    """
    Z = hedef(k.X, k.Y)
    ok = np.isfinite(Z)
    for dx, dy in (
        (pay, 0),
        (-pay, 0),
        (0, pay),
        (0, -pay),
        (pay, pay),
        (pay, -pay),
        (-pay, pay),
        (-pay, -pay),
    ):
        komsu = hedef(k.X + dx, k.Y + dy)
        ok &= ~(np.abs(komsu - Z) > 1e-9)
    fark = np.where(ok, k.z - Z, 0.0)
    i, j = np.unravel_index(np.argmin(fark), fark.shape), np.unravel_index(np.argmax(fark), fark.shape)
    alan = (k.X[1, 0] - k.X[0, 0]) * (k.Y[0, 1] - k.Y[0, 0])
    return Fark(
        dalma=max(0.0, -float(fark[i])),
        kalan=max(0.0, float(fark[j])),
        kalan_hacim=float(np.clip(fark, 0, None).sum() * alan),
        yer_dalma=(float(k.X[i]), float(k.Y[i])),
        yer_kalan=(float(k.X[j]), float(k.Y[j])),
    )
